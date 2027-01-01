"""Isolated PostgreSQL checks for versioned meter AES key history.

These tests are prepared with the 0040 implementation and are not a claim
that this suite has been executed. Throwaway AES/KEK material stays in this
process and a temporary file; it is never printed.
"""

from __future__ import annotations

import os
import pathlib
import tempfile
import threading
import uuid
from datetime import datetime, timedelta, timezone

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_keys.lookup import MeterAesLookupError, lookup_meter_aes_key_enc
from sjv_keys.meter_key import decrypt_meter_key, load_kek
from sjv_meter_import.importer import run_import
from sjv_meter_import.keys import load_aes_keys
from sjv_meter_import.manifest import load_manifest
from sjv_registry import (
    RegistryError,
    document_meter_aes_validity,
    register_meter,
    rotate_meter_aes_key,
)

URL = isolated_schema_url(("sjv_t_aes_keys", "sjv_t_aes_keys_r"))
HEAD = "0043_decode_d5_allowlist"
AES_KEY = b"SJVMETERKEY12345"
AES_KEY_OTHER = b"SJVMETERKEY54321"
KEK = bytes(range(32))
OTHER_KEK = bytes(range(32, 64))
PRAGUE = timezone(timedelta(hours=1))
T0 = datetime(2026, 1, 1, 0, 0, tzinfo=PRAGUE)
T1 = datetime(2026, 6, 1, 0, 0, tzinfo=PRAGUE)
T_BEFORE = datetime(2026, 3, 1, 0, 0, tzinfo=PRAGUE)
T_AFTER = datetime(2026, 7, 1, 0, 0, tzinfo=PRAGUE)


def fail(message):
    raise SystemExit(message)


def audit_time(value):
    if value is None:
        return None
    return datetime.fromisoformat(value)


def expect_sqlstate(conn, role, statement, sqlstate, params=None):
    try:
        with conn.transaction():
            if role is not None:
                conn.execute(f"SET LOCAL ROLE {role}")
            if params is None:
                conn.execute(statement)
            else:
                conn.execute(statement, params)
    except psycopg.Error as exc:
        if exc.sqlstate != sqlstate:
            fail(f"statement as {role} raised {exc.sqlstate}, expected {sqlstate}")
        return
    fail(f"statement as {role} was allowed")


def expect_registry(code, function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except RegistryError as exc:
        if AES_KEY.hex() in str(exc) or AES_KEY_OTHER.hex() in str(exc) or KEK.hex() in str(exc):
            fail("registry error leaked key material")
        if exc.code != code:
            fail(f"expected {code}, got {exc.code}")
        return
    fail(f"expected registry error {code}")


def expect_lookup(code, function, *args, **kwargs):
    conn = args[0]
    try:
        with conn.transaction():
            function(*args, **kwargs)
    except MeterAesLookupError as exc:
        if AES_KEY.hex() in str(exc) or KEK.hex() in str(exc):
            fail("lookup error leaked key material")
        if exc.code != code:
            fail(f"expected lookup {code}, got {exc.code}")
        return
    fail(f"expected lookup error {code}")


def become(conn, role):
    if role is None:
        conn.execute("RESET ROLE")
    else:
        conn.execute(f"SET ROLE {role}")
    conn.commit()
    current = conn.execute("SELECT current_user").fetchone()[0]
    expected = "sjv_bootstrap" if role is None else role
    if current != expected:
        fail(f"expected current_user {expected}, got {current}")


def seed(conn):
    suffix = datetime.now(timezone.utc).strftime("%H%M%S%f")
    conn.execute(
        "INSERT INTO users (email, display_name, password_hash, status) "
        "VALUES (%s, 'AesHist', 'x', 'active')",
        (f"aes-hist-{suffix}@sjv.test",),
    )
    user_id = conn.execute(
        "SELECT id FROM users WHERE email = %s",
        (f"aes-hist-{suffix}@sjv.test",),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO buildings (name, street, city, postal_code) VALUES (%s, 'T', 'Praha', '10000')",
        (f"AES-{suffix}",),
    )
    building_id = conn.execute(
        "SELECT id FROM buildings WHERE name = %s",
        (f"AES-{suffix}",),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number, floor) VALUES (%s, '1', 1)",
        (building_id,),
    )
    apartment_id = conn.execute(
        "SELECT id FROM apartments WHERE building_id = %s AND unit_number = '1'",
        (building_id,),
    ).fetchone()[0]
    return {"user_id": user_id, "apartment_id": apartment_id, "suffix": suffix}


def inspect_open_key(conn, meter_id):
    become(conn, None)
    row = conn.execute(
        """
        SELECT id, aes_key_enc, valid_from, valid_to, validity_certainty, validity_origin
          FROM meter_aes_keys
         WHERE meter_id = %s AND valid_to IS NULL
        """,
        (meter_id,),
    ).fetchone()
    become(conn, "sjv_api")
    return row


def audit_text(conn, request_id):
    become(conn, None)
    rows = conn.execute(
        """
        SELECT action, before::text, after::text, reason
          FROM audit_logs
         WHERE request_id = %s
         ORDER BY id
        """,
        (request_id,),
    ).fetchall()
    become(conn, "sjv_api")
    return rows


def assert_audit_clean(rows):
    for row in rows:
        blob = " ".join("" if item is None else str(item) for item in row).lower()
        if AES_KEY.hex() in blob or AES_KEY_OTHER.hex() in blob or KEK.hex() in blob:
            fail("audit contains plaintext AES or KEK")
        if "aes_key_enc" in blob:
            fail("audit mentions aes_key_enc")
        if "replay_mac" in blob or "aes_replay_mac" in blob:
            fail("audit mentions a replay MAC")


def seed_capture_fixture(
    conn,
    suffix,
    meter_id,
    captured_at=None,
    time_source="boot_epoch",
    time_uncertainty_ms=25,
    with_accepted_receipt=True,
):
    stamp = uuid.uuid4().hex[:10]
    received = datetime.now(timezone.utc) if captured_at is None else captured_at
    month = conn.execute(
        "SELECT date_trunc('month', %s::timestamptz AT TIME ZONE 'UTC')::date",
        (received,),
    ).fetchone()[0]
    conn.execute("SELECT sjv_ensure_raw_telegram_partition(%s)", (month,))
    conn.execute(
        "SELECT sjv_create_month_partition('ingest_payloads'::regclass, %s)",
        (month,),
    )
    conn.execute(
        "SELECT sjv_create_month_partition('ingest_receipts'::regclass, %s)",
        (month,),
    )
    conn.execute(
        "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
        (f"ESP-AES-{suffix}-{stamp}",),
    )
    device_id = conn.execute(
        "SELECT id FROM devices WHERE code = %s",
        (f"ESP-AES-{suffix}-{stamp}",),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO ingest_sources (code, kind, device_id) VALUES (%s, 'device', %s)",
        (f"src-aes-{suffix}-{stamp}", device_id),
    )
    source_id = conn.execute(
        "SELECT id FROM ingest_sources WHERE code = %s",
        (f"src-aes-{suffix}-{stamp}",),
    ).fetchone()[0]
    payload_id = conn.execute(
        """
        INSERT INTO ingest_payloads (
            partition_month, ingest_source_id, transport, received_at,
            content_kind, payload, origin
        ) VALUES (%s, %s, 'mqtt', %s, 'wmbus_frame', %s, 'received')
        RETURNING id
        """,
        (month, source_id, received, b"aes-capture-" + stamp.encode()),
    ).fetchone()[0]
    meter_key = conn.execute(
        "SELECT meter_key FROM meters WHERE id = %s",
        (meter_id,),
    ).fetchone()[0]
    frame = b"aes-canonical-" + stamp.encode()
    raw = conn.execute(
        """
        INSERT INTO raw_telegrams (
            partition_month, meter_key, meter_id, access_number, ci_field,
            canonical_frame, frame_hash, normalizer_version, anchor_at,
            time_source, first_server_received_at, receipt_count, decode_status
        ) VALUES (
            %s, %s, %s, 17, 120,
            %s, sha256(%s), 'aes-test', %s,
            %s, %s, 1, 'pending'
        )
        RETURNING id, partition_month, anchor_at
        """,
        (month, meter_key, meter_id, frame, frame, received, time_source, received),
    ).fetchone()
    if with_accepted_receipt:
        conn.execute(
            """
            INSERT INTO ingest_receipts (
                partition_month, server_received_at, payload_id, payload_partition_month,
                content_hash, item_index, ingest_source_id, device_id, status,
                raw_telegram_id, raw_partition_month, captured_at_est, time_source,
                time_uncertainty_ms
            ) VALUES (
                %s, %s, %s, %s,
                %s, 0, %s, %s, 'accepted',
                %s, %s, %s, %s, %s
            )
            """,
            (
                month,
                received,
                payload_id,
                month,
                b"\x21" * 32,
                source_id,
                device_id,
                raw[0],
                raw[1],
                raw[2],
                time_source,
                time_uncertainty_ms,
            ),
        )
    conn.commit()
    return {
        "raw_id": raw[0],
        "raw_month": raw[1],
        "anchor_at": raw[2],
        "source_id": source_id,
        "device_id": device_id,
        "month": month,
        "received": received,
        "stamp": stamp,
    }


def insert_followup_receipt(conn, capture, status, item_index):
    payload_id = conn.execute(
        """
        INSERT INTO ingest_payloads (
            partition_month, ingest_source_id, transport, received_at,
            content_kind, payload, origin
        ) VALUES (%s, %s, 'mqtt', %s, 'wmbus_frame', %s, 'received')
        RETURNING id
        """,
        (
            capture["month"],
            capture["source_id"],
            capture["received"],
            f"aes-followup-{capture['stamp']}-{item_index}".encode(),
        ),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO ingest_receipts (
            partition_month, server_received_at, payload_id, payload_partition_month,
            content_hash, item_index, ingest_source_id, device_id, status,
            raw_telegram_id, raw_partition_month, captured_at_est, time_source,
            time_uncertainty_ms
        ) VALUES (
            %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s, 'boot_epoch', 40
        )
        """,
        (
            capture["month"],
            capture["received"],
            payload_id,
            capture["month"],
            bytes([0x30 + item_index]) * 32,
            item_index,
            capture["source_id"],
            capture["device_id"],
            status,
            capture["raw_id"],
            capture["raw_month"],
            capture["anchor_at"],
        ),
    )
    conn.commit()


def register_with_key(conn, base, kek, wmbus_id, serial, request_id, valid_from=None):
    return register_meter(
        conn,
        manufacturer_code="KAM",
        wmbus_id=wmbus_id,
        nameplate_serial=serial,
        medium="cold_water",
        request_id=request_id,
        reason="register-aes-hist",
        actor_kind="user",
        actor_id=base["user_id"],
        wmbus_version=0x1A,
        wmbus_type=0x07,
        aes_key=AES_KEY,
        aes_valid_from=valid_from,
        kek_path=kek,
    )


def main():
    kek_dir = tempfile.TemporaryDirectory()
    kek_path = pathlib.Path(kek_dir.name) / "app-kek"
    kek_path.write_bytes(KEK)
    os.chmod(kek_path, 0o600)
    try:
        with psycopg.connect(URL) as conn:
            version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            if version != (HEAD,):
                fail(f"expected alembic head {HEAD}, got {version}")
            print(f"PASS alembic head {HEAD}")

            if conn.execute(
                """
                SELECT count(*)
                  FROM information_schema.columns
                 WHERE table_schema = 'public'
                   AND table_name = 'meters'
                   AND column_name = 'aes_key_enc'
                """
            ).fetchone()[0] != 0:
                fail("meters.aes_key_enc is still present")
            print("PASS meters.aes_key_enc is gone")

            base = seed(conn)
            conn.commit()
            kek = str(kek_path)
            become(conn, "sjv_api")

            meter_plain = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="A1000001",
                nameplate_serial=f"SN-NOAES-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-noaes-{base['suffix']}",
                reason="register-no-aes",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            if inspect_open_key(conn, meter_plain) is not None:
                fail("registration without AES created a key version")
            print("PASS registration without AES key")

            req_undoc = f"reg-undoc-{base['suffix']}"
            meter_undoc = register_with_key(
                conn,
                base,
                kek,
                "A1000002",
                f"SN-UNDOC-{base['suffix']}",
                req_undoc,
            )
            undoc = inspect_open_key(conn, meter_undoc)
            if undoc is None or undoc[2] is not None or undoc[4] != "undocumented":
                fail("first key without documented start is not undocumented")
            if decrypt_meter_key(load_kek(kek_path), undoc[1]) != AES_KEY:
                fail("undocumented envelope did not round-trip")
            become(conn, None)
            undoc_raw = seed_capture_fixture(
                conn, base["suffix"], meter_undoc, captured_at=T_AFTER
            )
            become(conn, "sjv_worker")
            expect_lookup(
                "undocumented_validity",
                lookup_meter_aes_key_enc,
                conn,
                undoc_raw["raw_id"],
                undoc_raw["raw_month"],
            )
            become(conn, "sjv_api")
            assert_audit_clean(audit_text(conn, req_undoc))
            print("PASS first registration stores undocumented key and lookup refuses it")

            req_doc = f"reg-doc-{base['suffix']}"
            meter_doc = register_with_key(
                conn,
                base,
                kek,
                "A1000003",
                f"SN-DOC-{base['suffix']}",
                req_doc,
                valid_from=T0,
            )
            documented = inspect_open_key(conn, meter_doc)
            if documented is None or documented[4] != "documented" or documented[2] != T0:
                fail("documented first key was not stored")
            if decrypt_meter_key(load_kek(kek_path), documented[1]) != AES_KEY:
                fail("documented envelope did not round-trip")
            replayed_doc = register_with_key(
                conn,
                base,
                kek,
                "A1000003",
                f"SN-DOC-{base['suffix']}",
                req_doc,
                valid_from=T0,
            )
            if replayed_doc != meter_doc:
                fail("identical AES register replay returned a different meter_id")
            expect_registry(
                "request_id_conflict",
                register_meter,
                conn,
                manufacturer_code="KAM",
                wmbus_id="A1000003",
                nameplate_serial=f"SN-DOC-{base['suffix']}",
                medium="cold_water",
                request_id=req_doc,
                reason="register-aes-hist",
                actor_kind="user",
                actor_id=base["user_id"],
                wmbus_version=0x1A,
                wmbus_type=0x07,
                aes_key=AES_KEY_OTHER,
                aes_valid_from=T0,
                kek_path=kek,
            )
            if inspect_open_key(conn, meter_doc)[1] != documented[1]:
                fail("AES register replay replaced the stored envelope")
            print("PASS first registration with documented AES key")

            before_meters = conn.execute("SELECT count(*) FROM meters").fetchone()[0]
            before_keys = None
            become(conn, None)
            before_keys = conn.execute("SELECT count(*) FROM meter_aes_keys").fetchone()[0]
            become(conn, "sjv_api")
            expect_registry(
                "duplicate_nameplate_serial",
                register_meter,
                conn,
                manufacturer_code="KAM",
                wmbus_id="A1000004",
                nameplate_serial=f"SN-DOC-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-atom-{base['suffix']}",
                reason="atomic-fail",
                wmbus_version=0x1A,
                wmbus_type=0x07,
                aes_key=AES_KEY,
                kek_path=kek,
            )
            become(conn, None)
            after_meters = conn.execute("SELECT count(*) FROM meters").fetchone()[0]
            after_keys = conn.execute("SELECT count(*) FROM meter_aes_keys").fetchone()[0]
            become(conn, "sjv_api")
            if after_meters != before_meters or after_keys != before_keys:
                fail("partial registration left a meter or AES key")
            print("PASS atomic registration failure leaves no meter or key")

            expect_registry(
                "missing_kek",
                register_meter,
                conn,
                manufacturer_code="KAM",
                wmbus_id="A1000005",
                nameplate_serial=f"SN-NOKEK-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-nokek-{base['suffix']}",
                reason="missing-kek",
                wmbus_version=0x1A,
                wmbus_type=0x07,
                aes_key=AES_KEY,
                kek_path=str(pathlib.Path(kek_dir.name) / "missing-kek"),
            )
            print("PASS missing KEK refuses registration")

            rotate_req = f"rot-1-{base['suffix']}"
            new_key_id = rotate_meter_aes_key(
                conn,
                meter_id=meter_doc,
                aes_key=AES_KEY_OTHER,
                valid_from=T1,
                request_id=rotate_req,
                reason="rotate-1",
                actor_kind="user",
                actor_id=base["user_id"],
                kek_path=kek,
            )
            replay_id = rotate_meter_aes_key(
                conn,
                meter_id=meter_doc,
                aes_key=AES_KEY_OTHER,
                valid_from=T1,
                request_id=rotate_req,
                reason="rotate-1",
                actor_kind="user",
                actor_id=base["user_id"],
                kek_path=kek,
            )
            if replay_id != new_key_id:
                fail("rotate replay returned a different key version")
            expect_registry(
                "request_id_conflict",
                rotate_meter_aes_key,
                conn,
                meter_id=meter_doc,
                aes_key=AES_KEY,
                valid_from=T1,
                request_id=rotate_req,
                reason="rotate-1",
                actor_kind="user",
                actor_id=base["user_id"],
                kek_path=kek,
            )
            become(conn, None)
            versions = conn.execute(
                """
                SELECT id, valid_from, valid_to, previous_key_id, aes_key_enc
                  FROM meter_aes_keys
                 WHERE meter_id = %s
                 ORDER BY id
                """,
                (meter_doc,),
            ).fetchall()
            rotate_audit = conn.execute(
                """
                SELECT before, after, reason, actor_kind, actor_id
                  FROM audit_logs
                 WHERE action = 'meter.aes.rotate'
                   AND request_id = %s
                """,
                (rotate_req,),
            ).fetchone()
            become(conn, "sjv_api")
            if len(versions) != 2 or versions[0][2] != T1 or versions[1][1] != T1:
                fail("rotation did not close the previous interval")
            if versions[1][3] != versions[0][0]:
                fail("rotation did not store previous_key_id")
            if decrypt_meter_key(load_kek(kek_path), versions[0][4]) != AES_KEY:
                fail("old envelope changed during rotation")
            if decrypt_meter_key(load_kek(kek_path), versions[1][4]) != AES_KEY_OTHER:
                fail("new envelope did not round-trip")
            if rotate_audit is None:
                fail("rotation audit is missing")
            before, after, stored_reason, stored_kind, stored_actor = rotate_audit
            if (
                not isinstance(before, dict)
                or before.get("id") != versions[0][0]
                or audit_time(before.get("valid_from")) != T0
                or before.get("valid_to") is not None
                or not isinstance(after, dict)
                or after.get("id") != versions[1][0]
                or after.get("previous_key_id") != versions[0][0]
                or audit_time(after.get("previous_valid_from")) != T0
                or audit_time(after.get("previous_valid_to")) != T1
                or audit_time(after.get("valid_from")) != T1
                or after.get("valid_to") is not None
                or stored_reason != "rotate-1"
                or stored_kind != "user"
                or stored_actor != base["user_id"]
            ):
                fail("rotation audit does not record previous and new intervals")
            assert_audit_clean(audit_text(conn, rotate_req))
            print("PASS rotation closes the previous interval")

            expect_sqlstate(
                conn,
                "sjv_api",
                "SELECT public.sjv_meter_aes_key_insert(%s, %s, %s, %s, %s, %s)",
                "23505",
                (meter_doc, versions[1][4], T_AFTER, "documented", "register", bytes(32)),
            )
            become(conn, None)
            expect_sqlstate(
                conn,
                None,
                """
                INSERT INTO meter_aes_keys (
                    meter_id, aes_key_enc, valid_from, validity_certainty,
                    validity_origin, replay_mac
                )
                VALUES (%s, %s, %s, 'documented', 'rotate', %s)
                """,
                "23505",
                (meter_doc, versions[1][4], T_AFTER, bytes(32)),
            )
            become(conn, "sjv_api")
            print("PASS second open interval is rejected")

            become(conn, None)
            expect_sqlstate(
                conn,
                None,
                """
                INSERT INTO meter_aes_keys (
                    meter_id, aes_key_enc, valid_from, valid_to,
                    validity_certainty, validity_origin, replay_mac
                )
                VALUES (
                    %s, %s, %s, %s, 'documented', 'rotate', %s
                )
                """,
                "23P01",
                (
                    meter_doc,
                    versions[1][4],
                    T_BEFORE,
                    T_AFTER,
                    bytes(32),
                ),
            )
            become(conn, "sjv_api")
            print("PASS overlapping documented intervals are rejected")

            become(conn, None)
            protected = conn.execute(
                """
                SELECT id, aes_key_enc
                  FROM meter_aes_keys
                 WHERE meter_id = %s AND valid_to IS NULL
                """,
                (meter_doc,),
            ).fetchone()
            if protected is None:
                fail("open AES key is missing before trigger checks")
            test_envelope = b"\x01" + b"\x11" * 44
            expect_sqlstate(
                conn,
                None,
                "DELETE FROM meter_aes_keys WHERE id = %s",
                "23514",
                (protected[0],),
            )
            expect_sqlstate(
                conn,
                None,
                "UPDATE meter_aes_keys SET aes_key_enc = %s WHERE id = %s",
                "23514",
                (test_envelope, protected[0]),
            )
            remaining = conn.execute(
                """
                SELECT id, aes_key_enc
                  FROM meter_aes_keys
                 WHERE id = %s
                """,
                (protected[0],),
            ).fetchone()
            if remaining is None or remaining[1] != protected[1]:
                fail("AES key trigger checks changed or removed the stored envelope")
            become(conn, "sjv_api")
            print("PASS AES key rows cannot be deleted or rewritten")

            expect_registry(
                "invalid_aes_key_sequence",
                rotate_meter_aes_key,
                conn,
                meter_id=meter_doc,
                aes_key=AES_KEY,
                valid_from=T1,
                request_id=f"rot-seq-{base['suffix']}",
                reason="rotate-seq",
                kek_path=kek,
            )
            print("PASS invalid rotation sequence is rejected")

            become(conn, None)
            raw_before = seed_capture_fixture(
                conn,
                base["suffix"],
                meter_doc,
                captured_at=T_BEFORE,
                time_uncertainty_ms=0,
            )
            raw_after = seed_capture_fixture(
                conn,
                base["suffix"],
                meter_doc,
                captured_at=T_AFTER,
                time_source="device_clock",
                time_uncertainty_ms=0,
            )
            raw_server_only = seed_capture_fixture(
                conn,
                base["suffix"],
                meter_doc,
                captured_at=T_AFTER,
                time_source="server_only",
                time_uncertainty_ms=0,
            )
            raw_missing_receipt = seed_capture_fixture(
                conn,
                base["suffix"],
                meter_doc,
                captured_at=T_BEFORE,
                with_accepted_receipt=False,
            )
            raw_boundary = seed_capture_fixture(
                conn,
                base["suffix"],
                meter_doc,
                captured_at=T1,
                time_uncertainty_ms=60_000,
            )
            raw_inside = seed_capture_fixture(
                conn,
                base["suffix"],
                meter_doc,
                captured_at=T_BEFORE,
                time_uncertainty_ms=60_000,
            )
            raw_next = seed_capture_fixture(
                conn,
                base["suffix"],
                meter_doc,
                captured_at=T1 - timedelta(seconds=30),
                time_uncertainty_ms=60_000,
            )
            become(conn, "sjv_worker")
            before = lookup_meter_aes_key_enc(
                conn, raw_before["raw_id"], raw_before["raw_month"]
            )
            after = lookup_meter_aes_key_enc(
                conn, raw_after["raw_id"], raw_after["raw_month"]
            )
            delayed = lookup_meter_aes_key_enc(
                conn, raw_before["raw_id"], raw_before["raw_month"]
            )
            if decrypt_meter_key(load_kek(kek_path), before["aes_key_enc"]) != AES_KEY:
                fail("telegram before rotation did not select the old key")
            if decrypt_meter_key(load_kek(kek_path), after["aes_key_enc"]) != AES_KEY_OTHER:
                fail("telegram after rotation did not select the new key")
            if delayed["key_id"] != before["key_id"]:
                fail("delayed processing used a later key")
            expect_lookup(
                "untrusted_capture_time",
                lookup_meter_aes_key_enc,
                conn,
                raw_server_only["raw_id"],
                raw_server_only["raw_month"],
            )
            expect_lookup(
                "untrusted_capture_time",
                lookup_meter_aes_key_enc,
                conn,
                raw_missing_receipt["raw_id"],
                raw_missing_receipt["raw_month"],
            )
            expect_lookup(
                "untrusted_capture_time",
                lookup_meter_aes_key_enc,
                conn,
                raw_boundary["raw_id"],
                raw_boundary["raw_month"],
            )
            inside = lookup_meter_aes_key_enc(
                conn, raw_inside["raw_id"], raw_inside["raw_month"]
            )
            if decrypt_meter_key(load_kek(kek_path), inside["aes_key_enc"]) != AES_KEY:
                fail("uncertainty inside the documented interval was refused")
            expect_lookup(
                "untrusted_capture_time",
                lookup_meter_aes_key_enc,
                conn,
                raw_next["raw_id"],
                raw_next["raw_month"],
            )
            print("PASS lookup uses capture time and refuses untrusted time")

            tampered = bytearray(after["aes_key_enc"])
            tampered[-1] ^= 0x01
            try:
                decrypt_meter_key(load_kek(kek_path), bytes(tampered))
            except Exception as exc:
                if getattr(exc, "code", None) != "authentication_failed":
                    fail(f"tampered tag raised {exc}")
            else:
                fail("tampered authentication tag was accepted")
            try:
                decrypt_meter_key(OTHER_KEK, after["aes_key_enc"])
            except Exception as exc:
                if getattr(exc, "code", None) not in ("authentication_failed", "invalid_kek"):
                    fail(f"wrong KEK raised {exc}")
            else:
                fail("wrong KEK decrypted the envelope")
            print("PASS wrong KEK and damaged tag are rejected")

            become(conn, "sjv_api")
            expect_registry(
                "undocumented_validity",
                rotate_meter_aes_key,
                conn,
                meter_id=meter_undoc,
                aes_key=AES_KEY_OTHER,
                valid_from=T1,
                request_id=f"rot-undoc-{base['suffix']}",
                reason="rotate-undoc",
                kek_path=kek,
            )
            document_meter_aes_validity(
                conn,
                meter_id=meter_undoc,
                valid_from=T0,
                request_id=f"doc-{base['suffix']}",
                reason="document-validity",
                actor_kind="user",
                actor_id=base["user_id"],
            )
            become(conn, "sjv_worker")
            documented_lookup = lookup_meter_aes_key_enc(
                conn, undoc_raw["raw_id"], undoc_raw["raw_month"]
            )
            if decrypt_meter_key(load_kek(kek_path), documented_lookup["aes_key_enc"]) != AES_KEY:
                fail("documented lookup did not return the stored envelope")
            print("PASS documenting validity enables lookup without inventing history")

            become(conn, "sjv_api")
            results = []
            errors = []
            barrier = threading.Barrier(2)

            def _rotate(request_id):
                other = psycopg.connect(URL)
                try:
                    become(other, "sjv_api")
                    barrier.wait()
                    key_id = rotate_meter_aes_key(
                        other,
                        meter_id=meter_doc,
                        aes_key=AES_KEY,
                        valid_from=T_AFTER,
                        request_id=request_id,
                        reason="rotate-conc",
                        kek_path=kek,
                    )
                    other.commit()
                    results.append(key_id)
                except RegistryError as exc:
                    errors.append(exc.code)
                finally:
                    other.close()

            threads = [
                threading.Thread(target=_rotate, args=(f"rot-conc-a-{base['suffix']}",)),
                threading.Thread(target=_rotate, args=(f"rot-conc-b-{base['suffix']}",)),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            if len(results) != 1 or errors != ["invalid_aes_key_sequence"]:
                fail(f"concurrent rotation outcome unexpected: results={len(results)} errors={errors}")
            become(conn, None)
            open_count = conn.execute(
                "SELECT count(*) FROM meter_aes_keys WHERE meter_id = %s AND valid_to IS NULL",
                (meter_doc,),
            ).fetchone()[0]
            become(conn, "sjv_api")
            if open_count != 1:
                fail("concurrent rotation left more than one open interval")
            print("PASS concurrent rotations of the same meter serialize")

            for role in ("sjv_api", "sjv_collector", "sjv_readonly", "sjv_worker"):
                expect_sqlstate(conn, role, "SELECT aes_key_enc FROM meter_aes_keys", "42501")
                expect_sqlstate(conn, role, "SELECT replay_mac FROM meter_aes_keys", "42501")
                expect_sqlstate(conn, role, "SELECT * FROM meter_aes_keys", "42501")
            expect_sqlstate(
                conn,
                "sjv_worker",
                "SELECT time_uncertainty_ms FROM ingest_receipts",
                "42501",
            )
            expect_sqlstate(
                conn,
                "sjv_worker",
                "SELECT public.sjv_meter_aes_key_replay_mac(%s)",
                "42501",
                (before["key_id"],),
            )
            become(conn, None)
            worker_table = conn.execute(
                "SELECT has_table_privilege('sjv_worker', 'meter_aes_keys', 'SELECT')"
            ).fetchone()[0]
            worker_envelope = conn.execute(
                """
                SELECT has_column_privilege(
                    'sjv_worker', 'meter_aes_keys', 'aes_key_enc', 'SELECT'
                )
                """
            ).fetchone()[0]
            worker_lookup = conn.execute(
                """
                SELECT has_function_privilege(
                    'sjv_worker',
                    'public.sjv_meter_aes_key_for_raw_telegram(bigint,date)',
                    'EXECUTE'
                )
                """
            ).fetchone()[0]
            worker_old_lookup = conn.execute(
                """
                SELECT has_function_privilege(
                    'sjv_worker',
                    'public.sjv_meter_aes_key_for_time(bigint,timestamptz,text,integer)',
                    'EXECUTE'
                )
                """
            ).fetchone()[0]
            worker_capture = conn.execute(
                """
                SELECT has_function_privilege(
                    'sjv_worker',
                    'public.sjv_raw_telegram_capture_time(bigint,date)',
                    'EXECUTE'
                )
                """
            ).fetchone()[0]
            if worker_table or worker_envelope:
                fail("sjv_worker still has direct SELECT on meter_aes_keys")
            if not worker_lookup or not worker_capture:
                fail("sjv_worker is missing DEFINER lookup or capture-time EXECUTE")
            if worker_old_lookup:
                fail("sjv_worker can still execute the caller-supplied time lookup")
            become(conn, "sjv_worker")
            via_function = conn.execute(
                """
                SELECT key_id, aes_key_enc, valid_from, valid_to
                  FROM public.sjv_meter_aes_key_for_raw_telegram(%s, %s)
                """,
                (raw_before["raw_id"], raw_before["raw_month"]),
            ).fetchone()
            if (
                via_function is None
                or via_function[0] != before["key_id"]
                or bytes(via_function[1]) != before["aes_key_enc"]
            ):
                fail("sjv_worker could not read the envelope through the allowed function")
            expect_sqlstate(
                conn,
                "sjv_worker",
                """
                SELECT key_id
                  FROM public.sjv_meter_aes_key_for_time(%s, %s, %s, %s)
                """,
                "42501",
                (meter_doc, T_BEFORE, "boot_epoch", 0),
            )
            print("PASS worker reads AES envelopes only through DEFINER lookup")

            expect_sqlstate(
                conn,
                "sjv_worker",
                "UPDATE meter_aes_keys SET valid_to = now() WHERE meter_id = %s",
                "42501",
                (meter_doc,),
            )
            expect_sqlstate(
                conn,
                "sjv_worker",
                "SELECT public.sjv_meter_aes_key_rotate(%s, %s, %s, %s)",
                "42501",
                (meter_doc, versions[1][4], T_AFTER + timedelta(days=1), bytes(32)),
            )
            print("PASS worker cannot change AES keys")

            become(conn, None)
            capture = seed_capture_fixture(conn, base["suffix"], meter_doc)
            become(conn, "sjv_worker")
            captured = conn.execute(
                """
                SELECT captured_at, time_source, time_uncertainty_ms
                  FROM public.sjv_raw_telegram_capture_time(%s, %s)
                """,
                (capture["raw_id"], capture["raw_month"]),
            ).fetchone()
            if (
                captured is None
                or captured[0] != capture["anchor_at"]
                or captured[1] != "boot_epoch"
                or captured[2] != 25
            ):
                fail("capture time did not return the founding accepted receipt")
            become(conn, None)
            insert_followup_receipt(conn, capture, "duplicate", 1)
            insert_followup_receipt(conn, capture, "duplicate_delivery", 2)
            accepted_count = conn.execute(
                """
                SELECT count(*)
                  FROM ingest_receipts
                 WHERE raw_telegram_id = %s
                   AND raw_partition_month = %s
                   AND status = 'accepted'
                """,
                (capture["raw_id"], capture["raw_month"]),
            ).fetchone()[0]
            if accepted_count != 1:
                fail("repeat delivery created another accepted receipt")
            become(conn, "sjv_worker")
            captured_again = conn.execute(
                """
                SELECT time_uncertainty_ms
                  FROM public.sjv_raw_telegram_capture_time(%s, %s)
                """,
                (capture["raw_id"], capture["raw_month"]),
            ).fetchone()
            if captured_again is None or captured_again[0] != 25:
                fail("duplicate receipts changed founding capture time")
            become(conn, None)
            insert_followup_receipt(conn, capture, "accepted", 3)
            become(conn, "sjv_worker")
            expect_sqlstate(
                conn,
                "sjv_worker",
                "SELECT captured_at FROM public.sjv_raw_telegram_capture_time(%s, %s)",
                "23514",
                (capture["raw_id"], capture["raw_month"]),
            )
            expect_lookup(
                "untrusted_capture_time",
                lookup_meter_aes_key_enc,
                conn,
                capture["raw_id"],
                capture["raw_month"],
            )
            become(conn, "sjv_api")
            print("PASS capture time uses exactly one founding accepted receipt")

            become(conn, None)
            owners = conn.execute(
                """
                SELECT p.proname, r.rolname, p.prosecdef, p.proconfig
                  FROM pg_proc AS p
                  JOIN pg_roles AS r ON r.oid = p.proowner
                 WHERE p.proname LIKE 'sjv_meter_aes_key_%'
                    OR p.proname = 'sjv_raw_telegram_capture_time'
                 ORDER BY p.proname
                """
            ).fetchall()
            if not owners:
                fail("AES DEFINER functions are missing")
            for name, owner, prosecdef, config in owners:
                if owner != "sjv_owner":
                    fail(f"{name} owner is {owner}")
                if name != "sjv_meter_aes_keys_protect" and prosecdef is not True:
                    fail(f"{name} is not SECURITY DEFINER")
                if config is None or "search_path=public, pg_temp" not in ",".join(config):
                    fail(f"{name} search_path is {config}")
            print("PASS AES DEFINER functions keep owner and search_path")

            directory = tempfile.TemporaryDirectory()
            try:
                aes_path = pathlib.Path(directory.name) / "aes-keys.json"
                aes_path.write_text(
                    '{"keys":[{"wmbus_id":"00aa00ae","aes_key_hex":"%s"}]}' % AES_KEY.hex(),
                    encoding="utf-8",
                )
                os.chmod(aes_path, 0o600)
                keys = load_aes_keys(aes_path)
                manifest = pathlib.Path(directory.name) / "manifest.json"
                manifest.write_text(
                    """
                    {
                      "meters": [
                        {
                          "manufacturer_code": "KAM",
                          "wmbus_id": "00aa00ae",
                          "wmbus_version": 26,
                          "wmbus_type": 7,
                          "nameplate_serial": "SN-IMP-%s",
                          "medium": "cold_water",
                          "apartment_id": %s,
                          "installed_at": "2026-02-01T00:00:00+01:00",
                          "initial_value": 0,
                          "reason": "import-aes-hist",
                          "display_name": "studená voda",
                          "display_order": 1
                        }
                      ]
                    }
                    """
                    % (base["suffix"], base["apartment_id"]),
                    encoding="utf-8",
                )
                os.chmod(manifest, 0o600)
                records = load_manifest(manifest)
                become(conn, "sjv_api")
                imported = run_import(
                    conn,
                    records,
                    keys=keys,
                    write=True,
                    kek_path=kek,
                    login_required=False,
                )
                if not imported.get("ok"):
                    fail("AES import apply failed")
                imported_id = imported["completed"][0]["meter_id"]
                imported_key = inspect_open_key(conn, imported_id)
                if imported_key is None or imported_key[4] != "undocumented":
                    fail("import invented an AES validity start")
                wrapped_before = imported_key[1]
                aes_path.write_text(
                    '{"keys":[{"wmbus_id":"00aa00ae","aes_key_hex":"%s"}]}'
                    % AES_KEY_OTHER.hex(),
                    encoding="utf-8",
                )
                os.chmod(aes_path, 0o600)
                keys_other = load_aes_keys(aes_path)
                repeated_import = run_import(
                    conn,
                    records,
                    keys=keys_other,
                    write=True,
                    kek_path=kek,
                    login_required=False,
                )
                logged_repeat = str(repeated_import)
                if AES_KEY.hex() in logged_repeat or AES_KEY_OTHER.hex() in logged_repeat or KEK.hex() in logged_repeat:
                    fail("repeated import result leaked key material")
                if not repeated_import.get("ok") or repeated_import.get("writes") != 0:
                    fail("repeated import of an already installed meter was not idempotent")
                wrapped_after = inspect_open_key(conn, imported_id)[1]
                if wrapped_after != wrapped_before:
                    fail("repeated import changed the stored AES key")
                print("PASS repeated import does not change the AES key")
            finally:
                directory.cleanup()

            print("PASS meter_aes_key_history_tests")
    finally:
        kek_dir.cleanup()


if __name__ == "__main__":
    main()
