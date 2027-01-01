"""Verify the isolated 0039 -> 0040 AES envelope upgrade path.

Runs only inside the isolated harness after the fixture from
``meter_aes_key_history_upgrade_seed.py`` and
``alembic upgrade 0040_meter_aes_key_history``. It does not use the live
database.
"""

from __future__ import annotations

import os
import pathlib
import tempfile
import uuid
from datetime import datetime, timedelta, timezone

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_keys.lookup import MeterAesLookupError, lookup_meter_aes_key_enc
from sjv_registry import RegistryError, register_meter

URL = isolated_schema_url(("sjv_t_aes_mig", "sjv_t_aes_mig_r"))
HEAD = "0040_meter_aes_key_history"
AES_KEY = b"SJVMETERKEY12345"
AES_KEY_OTHER = b"SJVMETERKEY54321"
KEK = bytes(range(32))
CAPTURED_AT = datetime(2026, 6, 1, 0, 0, tzinfo=timezone(timedelta(hours=1)))


def fail(message):
    raise SystemExit(message)


def expect_lookup(code, function, *args, **kwargs):
    conn = args[0]
    try:
        with conn.transaction():
            function(*args, **kwargs)
    except MeterAesLookupError as exc:
        if exc.code != code:
            fail(f"expected lookup {code}, got {exc.code}")
        return
    fail(f"expected lookup error {code}")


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


def seed_raw_telegram(conn, meter_id, captured_at):
    stamp = uuid.uuid4().hex[:10]
    month = conn.execute(
        "SELECT date_trunc('month', %s::timestamptz AT TIME ZONE 'UTC')::date",
        (captured_at,),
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
        (f"ESP-AES-MIG-{stamp}",),
    )
    device_id = conn.execute(
        "SELECT id FROM devices WHERE code = %s",
        (f"ESP-AES-MIG-{stamp}",),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO ingest_sources (code, kind, device_id) VALUES (%s, 'device', %s)",
        (f"src-aes-mig-{stamp}", device_id),
    )
    source_id = conn.execute(
        "SELECT id FROM ingest_sources WHERE code = %s",
        (f"src-aes-mig-{stamp}",),
    ).fetchone()[0]
    payload_id = conn.execute(
        """
        INSERT INTO ingest_payloads (
            partition_month, ingest_source_id, transport, received_at,
            content_kind, payload, origin
        ) VALUES (%s, %s, 'mqtt', %s, 'wmbus_frame', %s, 'received')
        RETURNING id
        """,
        (month, source_id, captured_at, b"aes-mig-" + stamp.encode()),
    ).fetchone()[0]
    meter_key = conn.execute(
        "SELECT meter_key FROM meters WHERE id = %s",
        (meter_id,),
    ).fetchone()[0]
    frame = b"aes-mig-canonical-" + stamp.encode()
    raw = conn.execute(
        """
        INSERT INTO raw_telegrams (
            partition_month, meter_key, meter_id, access_number, ci_field,
            canonical_frame, frame_hash, normalizer_version, anchor_at,
            time_source, first_server_received_at, receipt_count, decode_status
        ) VALUES (
            %s, %s, %s, 17, 120,
            %s, sha256(%s), 'aes-mig', %s,
            'boot_epoch', %s, 1, 'pending'
        )
        RETURNING id, partition_month
        """,
        (month, meter_key, meter_id, frame, frame, captured_at, captured_at),
    ).fetchone()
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
            %s, %s, %s, 'boot_epoch', 0
        )
        """,
        (
            month,
            captured_at,
            payload_id,
            month,
            b"\x41" * 32,
            source_id,
            device_id,
            raw[0],
            raw[1],
            captured_at,
        ),
    )
    conn.commit()
    return raw[0], raw[1]


def replay_historical_register(conn, fixture, kek_path, aes_key):
    return register_meter(
        conn,
        manufacturer_code="KAM",
        wmbus_id=fixture["hist_wmbus_id"],
        nameplate_serial=fixture["hist_serial"],
        medium="cold_water",
        request_id=fixture["hist_request_id"],
        reason=fixture["hist_reason"],
        actor_kind="system",
        wmbus_version=0x1A,
        wmbus_type=0x07,
        aes_key=aes_key,
        kek_path=kek_path,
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
            print("PASS meters.aes_key_enc is gone after 0040")

            row = conn.execute(
                """
                SELECT meter_with_key, meter_without_key, envelope,
                       hist_meter_id, hist_envelope, hist_request_id,
                       hist_wmbus_id, hist_serial, hist_reason
                  FROM public.sjv_aes_history_upgrade_fixture
                """
            ).fetchone()
            if row is None:
                fail("upgrade fixture is missing")
            fixture = {
                "meter_with_key": row[0],
                "meter_without_key": row[1],
                "envelope": row[2],
                "hist_meter_id": row[3],
                "hist_envelope": row[4],
                "hist_request_id": row[5],
                "hist_wmbus_id": row[6],
                "hist_serial": row[7],
                "hist_reason": row[8],
            }

            rows = conn.execute(
                """
                SELECT id, aes_key_enc, valid_from, valid_to, validity_certainty,
                       validity_origin, replay_mac
                  FROM meter_aes_keys
                 WHERE meter_id = %s
                """,
                (fixture["meter_with_key"],),
            ).fetchall()
            if len(rows) != 1:
                fail(f"expected one migrated envelope, got {len(rows)}")
            key_id, stored, valid_from, valid_to, certainty, origin, replay_mac = rows[0]
            if stored != fixture["envelope"]:
                fail("migrated envelope bytes differ from the 0039 source")
            if valid_from is not None or valid_to is not None:
                fail("migrated key invented a validity interval")
            if certainty != "undocumented" or origin != "migrated":
                fail("migrated key certainty or origin is wrong")
            if replay_mac is not None:
                fail("migration wrote a replay MAC without decrypting")
            print("PASS migrated envelope is copied unchanged and remains undocumented")

            empty = conn.execute(
                "SELECT count(*) FROM meter_aes_keys WHERE meter_id = %s",
                (fixture["meter_without_key"],),
            ).fetchone()[0]
            if empty != 0:
                fail("meter without AES received a key version")
            print("PASS meter without AES stays without a key version")

            raw_with_key = seed_raw_telegram(
                conn, fixture["meter_with_key"], CAPTURED_AT
            )
            raw_without_key = seed_raw_telegram(
                conn, fixture["meter_without_key"], CAPTURED_AT
            )
            conn.execute("SET ROLE sjv_worker")
            expect_lookup(
                "undocumented_validity",
                lookup_meter_aes_key_enc,
                conn,
                raw_with_key[0],
                raw_with_key[1],
            )
            expect_lookup(
                "aes_key_not_found",
                lookup_meter_aes_key_enc,
                conn,
                raw_without_key[0],
                raw_without_key[1],
            )
            conn.execute("RESET ROLE")
            print("PASS lookup does not use the migrated undocumented envelope")
            print(f"PASS migrated key id {key_id} stayed unused by lookup")

            hist_rows = conn.execute(
                """
                SELECT aes_key_enc, replay_mac, validity_origin
                  FROM meter_aes_keys
                 WHERE meter_id = %s
                """,
                (fixture["hist_meter_id"],),
            ).fetchall()
            if len(hist_rows) != 1:
                fail("historical AES meter did not migrate to one key version")
            if hist_rows[0][0] != fixture["hist_envelope"]:
                fail("historical envelope bytes changed during migration")
            if hist_rows[0][1] is not None or hist_rows[0][2] != "migrated":
                fail("historical migrated key is not replay_mac NULL / migrated")
            if conn.execute(
                """
                SELECT count(*)
                  FROM audit_logs
                 WHERE action = 'meter.aes.insert'
                   AND request_id = %s
                """,
                (fixture["hist_request_id"],),
            ).fetchone()[0] != 0:
                fail("migration invented a meter.aes.insert audit")

            conn.execute("SET ROLE sjv_api")
            expect_registry(
                "request_id_conflict",
                replay_historical_register,
                conn,
                fixture,
                str(kek_path),
                AES_KEY,
            )
            expect_registry(
                "request_id_conflict",
                replay_historical_register,
                conn,
                fixture,
                str(kek_path),
                AES_KEY_OTHER,
            )
            conn.execute("RESET ROLE")
            after = conn.execute(
                """
                SELECT aes_key_enc, replay_mac
                  FROM meter_aes_keys
                 WHERE meter_id = %s
                """,
                (fixture["hist_meter_id"],),
            ).fetchone()
            if after is None or after[0] != fixture["hist_envelope"] or after[1] is not None:
                fail("historical replay changed the stored envelope or wrote a MAC")
            print("PASS historical AES register replay is request_id_conflict")
            print("PASS meter_aes_key_history_upgrade_verify")
    finally:
        kek_dir.cleanup()


if __name__ == "__main__":
    main()
