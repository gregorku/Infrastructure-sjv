"""Isolated PostgreSQL checks for sjv_registry operations.

Positive registry writes run as sjv_api. Bootstrap is used only to seed
reference rows and to inspect AES columns that sjv_api must not read.
Throwaway AES/KEK material stays in this process and a temporary file; it
is never printed.
"""

import os
import pathlib
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_keys.meter_key import decrypt_meter_key, load_kek
from sjv_registry import (
    RegistryError,
    install_meter,
    register_meter,
    remove_meter,
    replace_meter,
)
from sjv_registry.identity import normalize_wmbus_id

URL = isolated_schema_url(("sjv_t_registry", "sjv_t_registry_r"))
HEAD = "0043_decode_d5_allowlist"
AES_KEY = b"SJVMETERKEY12345"
AES_KEY_OTHER = b"SJVMETERKEY54321"
AES_KEY_ZERO = bytes(16)
KEK = bytes(range(32))
PRAGUE = timezone(timedelta(hours=1))


def fail(message):
    raise SystemExit(message)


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


def expect_denied(conn, role, statement, params=None):
    expect_sqlstate(conn, role, statement, "42501", params)


def expect_display_name_check(conn, installation_id, value, allowed):
    conn.execute("SAVEPOINT display_name_check")
    try:
        conn.execute(
            "UPDATE meter_installations SET display_name = %s WHERE id = %s",
            (value, installation_id),
        )
    except psycopg.Error as exc:
        conn.execute("ROLLBACK TO SAVEPOINT display_name_check")
        conn.execute("RELEASE SAVEPOINT display_name_check")
        if allowed or exc.sqlstate != "23514":
            fail(
                "display_name CHECK rejected an allowed value"
                if allowed
                else f"display_name CHECK raised {exc.sqlstate}, expected 23514"
            )
        return
    conn.execute("ROLLBACK TO SAVEPOINT display_name_check")
    conn.execute("RELEASE SAVEPOINT display_name_check")
    if not allowed:
        fail("display_name CHECK accepted a whitespace-only or empty value")


def expect_registry(code, function, *args, **kwargs):
    try:
        function(*args, **kwargs)
    except RegistryError as exc:
        if AES_KEY.hex() in str(exc) or KEK.hex() in str(exc):
            fail("registry error leaked key material")
        if exc.code != code:
            fail(f"expected {code}, got {exc.code}")
        return
    fail(f"expected registry error {code}")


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
        "VALUES (%s, 'Registry', 'x', 'active')",
        (f"registry-{suffix}@sjv.test",),
    )
    user_id = conn.execute(
        "SELECT id FROM users WHERE email = %s",
        (f"registry-{suffix}@sjv.test",),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO buildings (name, street, city, postal_code) VALUES (%s, 'T', 'Praha', '10000')",
        (f"REG-{suffix}",),
    )
    building_id = conn.execute(
        "SELECT id FROM buildings WHERE name = %s",
        (f"REG-{suffix}",),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number, floor) VALUES (%s, '1', 1)",
        (building_id,),
    )
    apartment_id = conn.execute(
        "SELECT id FROM apartments WHERE building_id = %s AND unit_number = '1'",
        (building_id,),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO apartments (building_id, unit_number, floor) VALUES (%s, '2', 1)",
        (building_id,),
    )
    apartment_b = conn.execute(
        "SELECT id FROM apartments WHERE building_id = %s AND unit_number = '2'",
        (building_id,),
    ).fetchone()[0]
    nameplate = conn.execute(
        "SELECT id FROM source_streams WHERE code = 'nameplate'"
    ).fetchone()
    if nameplate is None:
        fail("nameplate source_stream missing")
    return {
        "user_id": user_id,
        "apartment_id": apartment_id,
        "apartment_b": apartment_b,
        "nameplate_id": nameplate[0],
        "suffix": suffix,
    }


def audit_blob(conn, request_id):
    rows = conn.execute(
        """
        SELECT action, before::text, after::text, reason, request_id
          FROM audit_logs
         WHERE request_id = %s
         ORDER BY id
        """,
        (request_id,),
    ).fetchall()
    return rows


def assert_no_secret(text):
    if text is None:
        return
    lowered = text.lower()
    if AES_KEY.hex() in lowered or AES_KEY.decode() in text or KEK.hex() in lowered:
        fail("plaintext AES or KEK found in stored text")
    if AES_KEY_OTHER.hex() in lowered or AES_KEY_OTHER.decode() in text:
        fail("plaintext AES or KEK found in stored text")
    if "aes_key_enc" in lowered:
        fail("audit text mentions aes_key_enc")
    if "replay_mac" in lowered or "aes_replay_mac" in lowered:
        fail("audit text mentions a replay MAC")


def register_payload(base, **overrides):
    payload = {
        "manufacturer_code": "KAM",
        "wmbus_id": "A1B2C3D4",
        "nameplate_serial": f"SN-IDEM-{base['suffix']}",
        "medium": "cold_water",
        "request_id": f"reg-idem-{base['suffix']}",
        "reason": "register-idem",
        "actor_kind": "user",
        "actor_id": base["user_id"],
        "wmbus_version": 0x1A,
        "wmbus_type": 0x07,
        "driver": "kamheat",
        "model": "V200",
        "primary_register": "volume",
        "unit": "m3",
        "dedup_window": 60,
        "max_flow_per_hour": "12.50",
        "status": "active",
        "note": "  attic  ",
        "kek_path": overrides.pop("kek_path"),
    }
    payload.update(overrides)
    return payload


def inspect_aes(conn, meter_id):
    become(conn, None)
    row = conn.execute(
        """
        SELECT k.aes_key_enc, m.aes_key_fingerprint
          FROM meters AS m
          LEFT JOIN meter_aes_keys AS k
            ON k.meter_id = m.id
           AND k.valid_to IS NULL
         WHERE m.id = %s
        """,
        (meter_id,),
    ).fetchone()
    become(conn, "sjv_api")
    return row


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

            isolation = conn.execute("SHOW transaction_isolation").fetchone()[0]
            if isolation != "read committed":
                fail(f"expected READ COMMITTED, got {isolation}")
            print("PASS default isolation is READ COMMITTED")

            base = seed(conn)
            conn.commit()
            kek = str(kek_path)
            meter_a_wmbus_id = f"{int(base['suffix']):x}"[-8:].rjust(8, "0")

            become(conn, "sjv_api")

            expect_registry(
                "invalid_manufacturer_code",
                register_meter,
                conn,
                manufacturer_code="K1",
                wmbus_id="01020304",
                nameplate_serial=f"SN-BAD-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-bad-mfr-{base['suffix']}",
                reason="invalid-identity",
                wmbus_version=1,
                wmbus_type=7,
            )
            expect_registry(
                "invalid_wmbus_id",
                register_meter,
                conn,
                manufacturer_code="KAM",
                wmbus_id="zz",
                nameplate_serial=f"SN-BADID-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-bad-id-{base['suffix']}",
                reason="invalid-identity",
                wmbus_version=1,
                wmbus_type=7,
            )
            print("PASS invalid identity rejected")

            req_a = f"reg-a-{base['suffix']}"
            meter_a = register_meter(
                conn,
                manufacturer_code="kam",
                wmbus_id=meter_a_wmbus_id.upper(),
                nameplate_serial=f"SN-A-{base['suffix']}",
                medium="cold_water",
                model="V200",
                request_id=f"  {req_a}  ",
                reason="register-a",
                actor_kind="user",
                actor_id=base["user_id"],
                wmbus_version=0x1A,
                wmbus_type=0x07,
                aes_key=AES_KEY,
                kek_path=kek,
            )
            stored = conn.execute(
                """
                SELECT manufacturer_code, wmbus_id, model, medium, meter_key
                  FROM meters
                 WHERE id = %s
                """,
                (meter_a,),
            ).fetchone()
            if stored[0].strip() != "KAM" or stored[1].strip() != meter_a_wmbus_id:
                fail("registered radio identity mismatch")
            if stored[2] != "V200" or stored[3] != "cold_water":
                fail("registered metadata mismatch")
            if stored[4] is None or len(bytes(stored[4])) != 6:
                fail("registered meter_key is not 6 bytes")
            aes_row = inspect_aes(conn, meter_a)
            if aes_row[0] is None or aes_row[0] == AES_KEY or AES_KEY in aes_row[0]:
                fail("plaintext AES stored in meter_aes_keys.aes_key_enc")
            if aes_row[1] is not None:
                fail("aes_key_fingerprint was written")
            if decrypt_meter_key(load_kek(kek_path), aes_row[0]) != AES_KEY:
                fail("wrapped AES did not round-trip")
            serial = conn.execute(
                """
                SELECT e.external_id
                  FROM meter_external_ids AS e
                  JOIN source_streams AS s ON s.id = e.source_stream_id
                 WHERE e.meter_id = %s AND s.code = 'nameplate'
                """,
                (meter_a,),
            ).fetchone()
            if serial != (f"SN-A-{base['suffix']}",):
                fail("nameplate serial missing")
            after = conn.execute(
                """
                SELECT after
                  FROM audit_logs
                 WHERE action = 'meter.register' AND request_id = %s
                """,
                (req_a,),
            ).fetchone()
            if after is None or after[0].get("aes_key_present") is not True:
                fail("register audit missing aes_key_present")
            if after[0].get("note") is not None:
                fail("register audit stored an unexpected note")
            for row in audit_blob(conn, req_a):
                for field in row:
                    if isinstance(field, str):
                        assert_no_secret(field)
                if row[4] != req_a:
                    fail("audit request_id mismatch")
            print("PASS register meter with nameplate and wrapped AES as sjv_api")

            before_meters = conn.execute("SELECT count(*) FROM meters").fetchone()[0]
            before_audit = conn.execute(
                "SELECT count(*) FROM audit_logs WHERE request_id = %s",
                (f"reg-dup-sn-{base['suffix']}",),
            ).fetchone()[0]
            expect_registry(
                "duplicate_nameplate_serial",
                register_meter,
                conn,
                manufacturer_code="KAM",
                wmbus_id="A1B2C3D5",
                nameplate_serial=f"SN-A-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-dup-sn-{base['suffix']}",
                reason="duplicate-serial",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            after_meters = conn.execute("SELECT count(*) FROM meters").fetchone()[0]
            after_audit = conn.execute(
                "SELECT count(*) FROM audit_logs WHERE request_id = %s",
                (f"reg-dup-sn-{base['suffix']}",),
            ).fetchone()[0]
            if after_meters != before_meters:
                fail("duplicate nameplate left a meters row")
            if after_audit != before_audit:
                fail("duplicate nameplate left an audit row")
            print("PASS duplicate nameplate serial rolled back")

            expect_registry(
                "duplicate_wmbus_id",
                register_meter,
                conn,
                manufacturer_code="APA",
                wmbus_id=meter_a_wmbus_id,
                nameplate_serial=f"SN-DUPID-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-dup-id-{base['suffix']}",
                reason="duplicate-id",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            print("PASS duplicate wmbus_id rejected")

            req_b = f"reg-b-{base['suffix']}"
            meter_b = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="B1B2C3D4",
                nameplate_serial=f"SN-B-{base['suffix']}",
                medium="cold_water",
                request_id=req_b,
                reason="register-b",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            print("PASS second meter registered without AES")

            idem = register_payload(base, kek_path=kek)
            meter_idem = register_meter(conn, **idem)
            replay_id = register_meter(conn, **idem)
            if replay_id != meter_idem:
                fail("replay returned a different meter_id")
            register_rows = conn.execute(
                """
                SELECT count(*)
                  FROM audit_logs
                 WHERE action = 'meter.register' AND request_id = %s
                """,
                (idem["request_id"],),
            ).fetchone()[0]
            if register_rows != 1:
                fail("replay inserted another meter.register audit")
            stored_after = conn.execute(
                """
                SELECT after
                  FROM audit_logs
                 WHERE action = 'meter.register' AND request_id = %s
                """,
                (idem["request_id"],),
            ).fetchone()[0]
            if stored_after.get("note") != "attic":
                fail("audit note is not canonical")
            if stored_after.get("dedup_window") != 60:
                fail("audit dedup_window is not whole seconds")
            if stored_after.get("max_flow_per_hour") != "12.5":
                fail("audit max_flow_per_hour is not a canonical decimal")
            print("PASS identical register replay returns the original meter")

            conflict_cases = (
                ("manufacturer_code", "APA"),
                ("wmbus_id", "A1B2C3D6"),
                ("nameplate_serial", f"SN-IDEM-X-{base['suffix']}"),
                ("medium", "hot_water"),
                ("wmbus_version", 0x1B),
                ("wmbus_type", 0x08),
                ("driver", "other"),
                ("model", "V100"),
                ("primary_register", "energy"),
                ("unit", "kWh"),
                ("status", "retired"),
                ("note", "cellar"),
                ("dedup_window", 30),
                ("max_flow_per_hour", "13"),
                ("reason", "register-other"),
                ("actor_kind", "system"),
                ("actor_id", base["user_id"] + 1),
            )
            for field, value in conflict_cases:
                changed = dict(idem)
                changed[field] = value
                if field == "actor_kind":
                    changed["actor_id"] = None
                expect_registry(
                    "request_id_conflict",
                    register_meter,
                    conn,
                    **changed,
                )
            print("PASS replay conflict on each relevant non-AES field")

            aes_idem = register_payload(
                base,
                kek_path=kek,
                request_id=f"reg-aes-idem-{base['suffix']}",
                nameplate_serial=f"SN-AES-IDEM-{base['suffix']}",
                wmbus_id="C1B2C3D4",
                aes_key=AES_KEY,
            )
            meter_aes = register_meter(conn, **aes_idem)
            same_aes = dict(aes_idem)
            replayed = register_meter(conn, **same_aes)
            if replayed != meter_aes:
                fail("identical AES replay returned a different meter_id")
            replay_aes = dict(aes_idem)
            replay_aes["aes_key"] = AES_KEY_OTHER
            expect_registry(
                "request_id_conflict",
                register_meter,
                conn,
                **replay_aes,
            )
            wrapped_before = inspect_aes(conn, meter_aes)[0]
            if decrypt_meter_key(load_kek(kek_path), wrapped_before) != AES_KEY:
                fail("replay overwrote the stored AES key")
            missing_aes = dict(aes_idem)
            missing_aes["aes_key"] = None
            expect_registry(
                "request_id_conflict",
                register_meter,
                conn,
                **missing_aes,
            )
            print("PASS AES replay conflict on a different key; stored AES is unchanged")

            zero_payload = register_payload(
                base,
                kek_path=kek,
                request_id=f"reg-aes-zero-{base['suffix']}",
                nameplate_serial=f"SN-AES-ZERO-{base['suffix']}",
                wmbus_id="C1B2C3D0",
                aes_key=AES_KEY_ZERO,
            )
            meter_zero_aes = register_meter(conn, **zero_payload)
            become(conn, None)
            meters_aes_column = conn.execute(
                """
                SELECT count(*)
                  FROM information_schema.columns
                 WHERE table_schema = 'public'
                   AND table_name = 'meters'
                   AND column_name = 'aes_key_enc'
                """
            ).fetchone()[0]
            insert_audit = conn.execute(
                """
                SELECT count(*)
                  FROM audit_logs
                 WHERE action = 'meter.aes.insert'
                   AND request_id = %s
                """,
                (zero_payload["request_id"],),
            ).fetchone()[0]
            become(conn, "sjv_api")
            if meters_aes_column != 0:
                fail("meters.aes_key_enc is still present")
            if insert_audit != 1:
                fail("zero AES registration did not write meter.aes.insert")
            wrapped_zero = inspect_aes(conn, meter_zero_aes)[0]
            if wrapped_zero is None or wrapped_zero == AES_KEY_ZERO:
                fail("zero AES key was not stored as an envelope")
            if decrypt_meter_key(load_kek(kek_path), wrapped_zero) != AES_KEY_ZERO:
                fail("stored zero AES envelope did not round-trip")
            replayed_zero = register_meter(conn, **dict(zero_payload))
            if replayed_zero != meter_zero_aes:
                fail("zero AES replay returned a different meter_id")
            other_zero = dict(zero_payload)
            other_zero["aes_key"] = AES_KEY
            expect_registry(
                "request_id_conflict",
                register_meter,
                conn,
                **other_zero,
            )
            if decrypt_meter_key(load_kek(kek_path), inspect_aes(conn, meter_zero_aes)[0]) != AES_KEY_ZERO:
                fail("conflicting replay changed the stored zero AES key")
            expect_sqlstate(
                conn,
                "sjv_api",
                """
                INSERT INTO meter_aes_keys (meter_id, aes_key_enc, validity_certainty, validity_origin)
                VALUES (%s, %s, 'undocumented', 'register')
                """,
                "42501",
                (meter_zero_aes, wrapped_zero),
            )
            print("PASS zero AES128 key registers, decrypts and replays through 0040")

            concurrent_payload = register_payload(
                base,
                kek_path=kek,
                request_id=f"reg-conc-{base['suffix']}",
                nameplate_serial=f"SN-CONC-{base['suffix']}",
                wmbus_id="D1B2C3D4",
            )
            results = []
            errors = []
            barrier = threading.Barrier(2)

            def worker():
                try:
                    with psycopg.connect(URL) as other:
                        other.execute("SET ROLE sjv_api")
                        barrier.wait(timeout=10)
                        results.append(register_meter(other, **concurrent_payload))
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=20)
            if errors:
                fail(f"concurrent replay failed: {errors[0]}")
            if len(results) != 2 or results[0] != results[1]:
                fail(f"concurrent replay meter ids: {results}")
            concurrent_audits = conn.execute(
                """
                SELECT count(*)
                  FROM audit_logs
                 WHERE action = 'meter.register' AND request_id = %s
                """,
                (concurrent_payload["request_id"],),
            ).fetchone()[0]
            concurrent_wmbus_id = normalize_wmbus_id(concurrent_payload["wmbus_id"])
            concurrent_meters = conn.execute(
                "SELECT count(*) FROM meters WHERE wmbus_id = %s",
                (concurrent_wmbus_id,),
            ).fetchone()[0]
            if concurrent_audits != 1 or concurrent_meters != 1:
                fail("concurrent replay left extra meters or audit rows")
            print("PASS concurrent register replay of the same request_id")

            installed_at = datetime(2026, 1, 1, 0, 0, tzinfo=PRAGUE)
            req_inst = f"inst-a-{base['suffix']}"
            inst_a = install_meter(
                conn,
                meter_id=meter_a,
                apartment_id=base["apartment_id"],
                installed_at=installed_at,
                initial_value=0,
                reason="install-a",
                request_id=req_inst,
                actor_kind="user",
                actor_id=base["user_id"],
                location="koupelna",
                created_by=base["user_id"],
                display_name="koupelna voda",
                display_order=1,
            )
            expect_registry(
                "installation_already_open",
                install_meter,
                conn,
                meter_id=meter_a,
                apartment_id=base["apartment_b"],
                installed_at=datetime(2026, 6, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=0,
                reason="overlap",
                request_id=f"inst-overlap-{base['suffix']}",
                created_by=base["user_id"],
                display_name="jiny byt",
                display_order=1,
            )
            print("PASS install as sjv_api and second open installation rejected")

            expect_registry(
                "meter_not_found",
                install_meter,
                conn,
                meter_id=9_000_000_001,
                apartment_id=base["apartment_id"],
                installed_at=installed_at,
                initial_value=0,
                reason="missing-meter",
                request_id=f"inst-missing-{base['suffix']}",
                created_by=base["user_id"],
                display_name="chybejici",
                display_order=9,
            )
            print("PASS missing meter lock maps to meter_not_found")

            req_rm = f"rm-a-{base['suffix']}"
            remove_meter(
                conn,
                meter_id=meter_a,
                removed_at=datetime(2026, 6, 1, 0, 0, tzinfo=PRAGUE),
                final_value=12.5,
                reason="remove-a",
                request_id=req_rm,
                actor_kind="user",
                actor_id=base["user_id"],
            )
            history = conn.execute(
                """
                SELECT removed_at IS NOT NULL, final_value, display_name, display_order
                  FROM meter_installations
                 WHERE id = %s
                """,
                (inst_a,),
            ).fetchone()
            if history is None or history[0] is not True:
                fail("removal did not close the installation")
            if history[1] != Decimal("12.5"):
                fail("removal stored a different final_value")
            if history[2] != "koupelna voda" or history[3] != 1:
                fail("historical installation lost display_name or display_order")
            if conn.execute("SELECT count(*) FROM meters WHERE id = %s", (meter_a,)).fetchone()[0] != 1:
                fail("removal deleted the meter")
            print("PASS remove as sjv_api keeps installation history")

            expect_registry(
                "overlapping_installation",
                install_meter,
                conn,
                meter_id=meter_a,
                apartment_id=base["apartment_id"],
                installed_at=datetime(2026, 3, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=0,
                reason="overlap-history",
                request_id=f"inst-overlap-hist-{base['suffix']}",
                created_by=base["user_id"],
                display_name="prekryv historie",
                display_order=2,
            )
            print("PASS overlapping closed installation rejected")

            inst_a2 = install_meter(
                conn,
                meter_id=meter_a,
                apartment_id=base["apartment_id"],
                installed_at=datetime(2026, 7, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=12.5,
                reason="reinstall-a",
                request_id=f"reinst-a-{base['suffix']}",
                created_by=base["user_id"],
                display_name="koupelna voda",
                display_order=1,
            )
            req_rep = f"rep-{base['suffix']}"
            replaced = replace_meter(
                conn,
                old_meter_id=meter_a,
                new_meter_id=meter_b,
                performed_at=datetime(2026, 12, 1, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-vadne",
                final_value=20,
                initial_value=0,
                request_id=req_rep,
                created_by=base["user_id"],
                actor_kind="user",
                actor_id=base["user_id"],
                seal_number="SEAL-2",
            )
            old_open = conn.execute(
                "SELECT removed_at FROM meter_installations WHERE id = %s",
                (inst_a2,),
            ).fetchone()[0]
            new_open = conn.execute(
                """
                SELECT meter_id, apartment_id, removed_at, initial_value
                  FROM meter_installations
                 WHERE id = %s
                """,
                (replaced["new_installation_id"],),
            ).fetchone()
            if old_open is None:
                fail("replacement did not close the old installation")
            if new_open[0] != meter_b or new_open[1] != base["apartment_id"] or new_open[2] is not None:
                fail("replacement did not open the new installation")
            old_aes = inspect_aes(conn, meter_a)[0]
            new_aes = inspect_aes(conn, meter_b)[0]
            if old_aes is None or AES_KEY in old_aes:
                fail("old AES missing or stored in plaintext after replacement")
            if new_aes is not None:
                fail("replacement copied AES onto the new meter")
            actions = [row[0] for row in audit_blob(conn, req_rep)]
            if actions != ["meter.replace.close", "meter.replace.open", "meter.replace"]:
                fail(f"replacement audit actions unexpected: {actions}")
            for row in audit_blob(conn, req_rep):
                for field in row:
                    if isinstance(field, str):
                        assert_no_secret(field)
            print("PASS replacement as sjv_api; AES not transferred; shared request_id")

            historical_at = datetime(2018, 1, 1, 0, 0, tzinfo=PRAGUE)
            meter_null = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3D4",
                nameplate_serial=f"SN-NULL-{base['suffix']}",
                medium="heat_cost_allocator",
                request_id=f"reg-null-{base['suffix']}",
                reason="register-null",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            req_null = f"inst-null-{base['suffix']}"
            inst_null = install_meter(
                conn,
                meter_id=meter_null,
                apartment_id=base["apartment_id"],
                installed_at=historical_at,
                initial_value=None,
                reason="historical-undocumented",
                request_id=req_null,
                actor_kind="user",
                actor_id=base["user_id"],
                created_by=base["user_id"],
                display_name="topení 1",
                display_order=2,
            )
            stored_null = conn.execute(
                """
                SELECT initial_value, installed_at
                  FROM meter_installations
                 WHERE id = %s
                """,
                (inst_null,),
            ).fetchone()
            if stored_null is None or stored_null[0] is not None:
                fail("undocumented first installation stored a non-NULL initial_value")
            if stored_null[1] != historical_at:
                fail("undocumented first installation changed installed_at")
            audit_null = conn.execute(
                """
                SELECT after
                  FROM audit_logs
                 WHERE action = 'meter.install' AND request_id = %s
                """,
                (req_null,),
            ).fetchone()
            if audit_null is None or audit_null[0].get("initial_value") is not None:
                fail("install audit did not keep NULL initial_value")
            print("PASS first installation with undocumented initial_value")

            meter_zero = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3D5",
                nameplate_serial=f"SN-ZERO-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-zero-{base['suffix']}",
                reason="register-zero",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            req_zero = f"inst-zero-{base['suffix']}"
            inst_zero = install_meter(
                conn,
                meter_id=meter_zero,
                apartment_id=base["apartment_b"],
                installed_at=datetime(2023, 1, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=0,
                reason="historical-zero",
                request_id=req_zero,
                actor_kind="user",
                actor_id=base["user_id"],
                created_by=base["user_id"],
                display_name="studená voda",
                display_order=1,
            )
            stored_zero = conn.execute(
                "SELECT initial_value FROM meter_installations WHERE id = %s",
                (inst_zero,),
            ).fetchone()
            if stored_zero is None or stored_zero[0] != Decimal("0"):
                fail("first installation with initial_value=0 did not store zero")
            print("PASS first installation with initial_value=0")

            remove_meter(
                conn,
                meter_id=meter_zero,
                removed_at=datetime(2026, 6, 1, 0, 0, tzinfo=PRAGUE),
                final_value=4,
                reason="remove-zero",
                request_id=f"rm-zero-{base['suffix']}",
                actor_kind="user",
                actor_id=base["user_id"],
            )
            expect_registry(
                "invalid_initial_value",
                install_meter,
                conn,
                meter_id=meter_zero,
                apartment_id=base["apartment_b"],
                installed_at=datetime(2026, 7, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=None,
                reason="reinstall-null",
                request_id=f"reinst-null-{base['suffix']}",
                created_by=base["user_id"],
                display_name="studená voda",
                display_order=1,
            )
            print("PASS second installation with NULL initial_value rejected")

            meter_conc = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3DC",
                nameplate_serial=f"SN-CONCINST-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-concinst-{base['suffix']}",
                reason="register-concinst",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            # Other connections cannot lock or install an uncommitted meter row.
            conn.commit()
            conc_results = []
            conc_errors = []
            conc_barrier = threading.Barrier(2)

            def concurrent_first_install(request_suffix, apartment_id):
                try:
                    with psycopg.connect(URL) as other:
                        other.execute("SET ROLE sjv_api")
                        conc_barrier.wait(timeout=10)
                        conc_results.append(
                            install_meter(
                                other,
                                meter_id=meter_conc,
                                apartment_id=apartment_id,
                                installed_at=datetime(2018, 1, 1, 0, 0, tzinfo=PRAGUE),
                                initial_value=None,
                                reason="concurrent-first-null",
                                request_id=f"inst-conc-{request_suffix}-{base['suffix']}",
                                created_by=base["user_id"],
                                display_name="soubeh",
                                display_order=3,
                            )
                        )
                except Exception as exc:
                    conc_errors.append(exc)

            conc_apartments = (base["apartment_id"], base["apartment_b"])
            conc_threads = [
                threading.Thread(
                    target=concurrent_first_install,
                    args=(index, apartment_id),
                )
                for index, apartment_id in enumerate(conc_apartments)
            ]
            for thread in conc_threads:
                thread.start()
            for thread in conc_threads:
                thread.join(timeout=20)
            alive = [thread.name for thread in conc_threads if thread.is_alive()]
            if alive:
                fail(
                    "concurrent first NULL installations timed out with workers still running: "
                    f"{alive}"
                )
            conc_rows = conn.execute(
                """
                SELECT count(*), count(*) FILTER (WHERE initial_value IS NULL)
                  FROM meter_installations
                 WHERE meter_id = %s
                """,
                (meter_conc,),
            ).fetchone()
            if len(conc_results) == 2 and not conc_errors:
                fail("both concurrent first NULL installations succeeded")
            if not conc_results and len(conc_errors) == 2:
                fail(
                    "both concurrent first NULL installations failed: "
                    f"{[getattr(exc, 'code', type(exc).__name__) for exc in conc_errors]}"
                )
            if len(conc_results) != 1 or len(conc_errors) != 1:
                fail(
                    "concurrent first NULL installations were not serialized: "
                    f"ok={len(conc_results)} err={len(conc_errors)} "
                    f"errors={[getattr(exc, 'code', type(exc).__name__) for exc in conc_errors]}"
                )
            conc_error = conc_errors[0]
            if not isinstance(conc_error, RegistryError) or conc_error.code not in (
                "invalid_initial_value",
                "overlapping_installation",
            ):
                fail(
                    "concurrent first NULL installation failed with an unexpected error: "
                    f"{getattr(conc_error, 'code', type(conc_error).__name__)}"
                )
            if conc_rows != (1, 1):
                fail(f"concurrent first NULL installations left unexpected rows: {conc_rows}")
            print("PASS concurrent first NULL installations cannot both succeed")

            meter_old_null_final = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3D6",
                nameplate_serial=f"SN-OLDF-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-oldf-{base['suffix']}",
                reason="register-oldf",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            meter_new_null_final = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3D7",
                nameplate_serial=f"SN-NEWF-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-newf-{base['suffix']}",
                reason="register-newf",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            install_meter(
                conn,
                meter_id=meter_old_null_final,
                apartment_id=base["apartment_id"],
                installed_at=datetime(2026, 2, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=5,
                reason="install-oldf",
                request_id=f"inst-oldf-{base['suffix']}",
                created_by=base["user_id"],
                display_name="vymena final",
                display_order=4,
            )
            expect_registry(
                "invalid_final_value",
                replace_meter,
                conn,
                old_meter_id=meter_old_null_final,
                new_meter_id=meter_new_null_final,
                performed_at=datetime(2026, 8, 1, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-null-final",
                final_value=None,
                initial_value=0,
                request_id=f"rep-null-final-{base['suffix']}",
                created_by=base["user_id"],
            )
            print("PASS replacement with NULL final_value rejected")

            meter_old_null_initial = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3D8",
                nameplate_serial=f"SN-OLDI-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-oldi-{base['suffix']}",
                reason="register-oldi",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            meter_new_null_initial = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3D9",
                nameplate_serial=f"SN-NEWI-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-newi-{base['suffix']}",
                reason="register-newi",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            install_meter(
                conn,
                meter_id=meter_old_null_initial,
                apartment_id=base["apartment_b"],
                installed_at=datetime(2026, 2, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=7,
                reason="install-oldi",
                request_id=f"inst-oldi-{base['suffix']}",
                created_by=base["user_id"],
                display_name="vymena initial",
                display_order=2,
            )
            expect_registry(
                "invalid_initial_value",
                replace_meter,
                conn,
                old_meter_id=meter_old_null_initial,
                new_meter_id=meter_new_null_initial,
                performed_at=datetime(2026, 8, 1, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-null-initial",
                final_value=9,
                initial_value=None,
                request_id=f"rep-null-initial-{base['suffix']}",
                created_by=base["user_id"],
            )
            print("PASS replacement with NULL initial_value rejected")

            meter_old_ok = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3DA",
                nameplate_serial=f"SN-OLDOK-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-oldok-{base['suffix']}",
                reason="register-oldok",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            meter_new_ok = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3DB",
                nameplate_serial=f"SN-NEWOK-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-newok-{base['suffix']}",
                reason="register-newok",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            inst_old_ok = install_meter(
                conn,
                meter_id=meter_old_ok,
                apartment_id=base["apartment_id"],
                installed_at=datetime(2026, 3, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=1,
                reason="install-oldok",
                request_id=f"inst-oldok-{base['suffix']}",
                created_by=base["user_id"],
                display_name="vymena ok",
                display_order=5,
            )
            replaced_ok = replace_meter(
                conn,
                old_meter_id=meter_old_ok,
                new_meter_id=meter_new_ok,
                performed_at=datetime(2026, 9, 1, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-numeric",
                final_value=11,
                initial_value=0,
                request_id=f"rep-numeric-{base['suffix']}",
                created_by=base["user_id"],
            )
            closed_ok = conn.execute(
                "SELECT removed_at, final_value FROM meter_installations WHERE id = %s",
                (inst_old_ok,),
            ).fetchone()
            opened_ok = conn.execute(
                "SELECT initial_value FROM meter_installations WHERE id = %s",
                (replaced_ok["new_installation_id"],),
            ).fetchone()
            if closed_ok is None or closed_ok[0] is None or closed_ok[1] != Decimal("11"):
                fail("numeric replacement did not close the old installation")
            if opened_ok is None or opened_ok[0] != Decimal("0"):
                fail("numeric replacement did not store the new initial_value")
            print("PASS replacement with documented numeric values")

            meter_disp_a = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3E1",
                nameplate_serial=f"SN-DISPA-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-dispa-{base['suffix']}",
                reason="register-dispa",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            meter_disp_b = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3E2",
                nameplate_serial=f"SN-DISPB-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-dispb-{base['suffix']}",
                reason="register-dispb",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            meter_disp_c = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3E3",
                nameplate_serial=f"SN-DISPC-{base['suffix']}",
                medium="hot_water",
                request_id=f"reg-dispc-{base['suffix']}",
                reason="register-dispc",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            expect_registry(
                "invalid_display_name",
                install_meter,
                conn,
                meter_id=meter_disp_a,
                apartment_id=base["apartment_id"],
                installed_at=datetime(2026, 4, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=0,
                reason="empty-name",
                request_id=f"inst-empty-name-{base['suffix']}",
                created_by=base["user_id"],
                display_name="  ",
                display_order=6,
            )
            expect_registry(
                "invalid_display_order",
                install_meter,
                conn,
                meter_id=meter_disp_a,
                apartment_id=base["apartment_id"],
                installed_at=datetime(2026, 4, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=0,
                reason="zero-order",
                request_id=f"inst-zero-order-{base['suffix']}",
                created_by=base["user_id"],
                display_name="studená voda",
                display_order=0,
            )
            expect_registry(
                "invalid_display_order",
                install_meter,
                conn,
                meter_id=meter_disp_a,
                apartment_id=base["apartment_id"],
                installed_at=datetime(2026, 4, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=0,
                reason="neg-order",
                request_id=f"inst-neg-order-{base['suffix']}",
                created_by=base["user_id"],
                display_name="studená voda",
                display_order=-2,
            )
            inst_disp_a = install_meter(
                conn,
                meter_id=meter_disp_a,
                apartment_id=base["apartment_id"],
                installed_at=datetime(2026, 4, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=0,
                reason="install-dispa",
                request_id=f"inst-dispa-{base['suffix']}",
                created_by=base["user_id"],
                display_name="studená voda",
                display_order=6,
                location="stoupacka",
            )
            stored_disp = conn.execute(
                """
                SELECT display_name, display_order, location
                  FROM meter_installations
                 WHERE id = %s
                """,
                (inst_disp_a,),
            ).fetchone()
            if stored_disp != ("studená voda", 6, "stoupacka"):
                fail("install did not store display name, order and location separately")
            audit_disp = conn.execute(
                """
                SELECT after
                  FROM audit_logs
                 WHERE action = 'meter.install' AND request_id = %s
                """,
                (f"inst-dispa-{base['suffix']}",),
            ).fetchone()
            if (
                audit_disp is None
                or audit_disp[0].get("display_name") != "studená voda"
                or audit_disp[0].get("display_order") != 6
            ):
                fail("install audit omitted display name or order")
            print("PASS install stores display name and order")

            expect_registry(
                "duplicate_display_order",
                install_meter,
                conn,
                meter_id=meter_disp_c,
                apartment_id=base["apartment_id"],
                installed_at=datetime(2026, 4, 2, 0, 0, tzinfo=PRAGUE),
                initial_value=0,
                reason="dup-order",
                request_id=f"inst-dup-order-{base['suffix']}",
                created_by=base["user_id"],
                display_name="teplá voda",
                display_order=6,
            )
            print("PASS two open installations cannot share display_order")

            inst_disp_b = install_meter(
                conn,
                meter_id=meter_disp_b,
                apartment_id=base["apartment_b"],
                installed_at=datetime(2026, 4, 1, 0, 0, tzinfo=PRAGUE),
                initial_value=1,
                reason="install-dispb",
                request_id=f"inst-dispb-{base['suffix']}",
                created_by=base["user_id"],
                display_name="topení 1",
                display_order=8,
            )
            req_rep_disp = f"rep-disp-{base['suffix']}"
            replaced_disp = replace_meter(
                conn,
                old_meter_id=meter_disp_a,
                new_meter_id=meter_disp_c,
                performed_at=datetime(2026, 10, 1, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-display",
                final_value=9,
                initial_value=0,
                request_id=req_rep_disp,
                created_by=base["user_id"],
            )
            closed_disp = conn.execute(
                """
                SELECT display_name, display_order, removed_at IS NOT NULL
                  FROM meter_installations
                 WHERE id = %s
                """,
                (inst_disp_a,),
            ).fetchone()
            opened_disp = conn.execute(
                """
                SELECT display_name, display_order
                  FROM meter_installations
                 WHERE id = %s
                """,
                (replaced_disp["new_installation_id"],),
            ).fetchone()
            old_status = conn.execute(
                "SELECT status FROM meters WHERE id = %s",
                (meter_disp_a,),
            ).fetchone()[0]
            if closed_disp != ("studená voda", 6, True):
                fail("closed installation lost its original display values")
            if opened_disp != ("studená voda", 6):
                fail("replacement did not inherit display name and order")
            if old_status != "active":
                fail("ordinary replacement changed meters.status")
            print("PASS replacement inherits display name and order")

            meter_disp_d = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3E4",
                nameplate_serial=f"SN-DISPD-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-dispd-{base['suffix']}",
                reason="register-dispd",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            req_rep_change = f"rep-disp-change-{base['suffix']}"
            replaced_change = replace_meter(
                conn,
                old_meter_id=meter_disp_b,
                new_meter_id=meter_disp_d,
                performed_at=datetime(2026, 11, 1, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-display-zmena",
                final_value=3,
                initial_value=0,
                request_id=req_rep_change,
                created_by=base["user_id"],
                display_name="topení 2",
                display_order=9,
            )
            closed_b = conn.execute(
                "SELECT display_name, display_order FROM meter_installations WHERE id = %s",
                (inst_disp_b,),
            ).fetchone()
            opened_d = conn.execute(
                """
                SELECT display_name, display_order
                  FROM meter_installations
                 WHERE id = %s
                """,
                (replaced_change["new_installation_id"],),
            ).fetchone()
            change_audit = conn.execute(
                """
                SELECT before, after
                  FROM audit_logs
                 WHERE action = 'meter.replace' AND request_id = %s
                """,
                (req_rep_change,),
            ).fetchone()
            if closed_b != ("topení 1", 8):
                fail("explicit replacement change rewrote the closed installation")
            if opened_d != ("topení 2", 9):
                fail("explicit replacement change was not stored on the new installation")
            if (
                change_audit is None
                or change_audit[0] is not None
                or not isinstance(change_audit[1], dict)
                or change_audit[1].get("old_display_name") != "topení 1"
                or change_audit[1].get("new_display_name") != "topení 2"
                or change_audit[1].get("new_display_order") != 9
            ):
                fail("explicit display change was not audited")
            print("PASS explicit replacement display change is audited")

            meter_disp_e = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3E5",
                nameplate_serial=f"SN-DISPE-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-dispe-{base['suffix']}",
                reason="register-dispe",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            before_fail = conn.execute(
                "SELECT count(*) FROM meter_installations"
            ).fetchone()[0]
            expect_registry(
                "invalid_display_order",
                replace_meter,
                conn,
                old_meter_id=meter_disp_c,
                new_meter_id=meter_disp_e,
                performed_at=datetime(2026, 12, 15, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-spatne-poradi",
                final_value=4,
                initial_value=0,
                request_id=f"rep-bad-order-{base['suffix']}",
                created_by=base["user_id"],
                display_order=0,
            )
            still_open = conn.execute(
                "SELECT removed_at FROM meter_installations WHERE id = %s",
                (replaced_disp["new_installation_id"],),
            ).fetchone()[0]
            after_fail = conn.execute(
                "SELECT count(*) FROM meter_installations"
            ).fetchone()[0]
            if still_open is not None or after_fail != before_fail:
                fail("invalid replacement left a partial write")
            print("PASS invalid replacement display change writes nothing")

            meter_hist_old = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3E6",
                nameplate_serial=f"SN-HISTO-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-histo-{base['suffix']}",
                reason="register-histo",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            meter_hist_new = register_meter(
                conn,
                manufacturer_code="KAM",
                wmbus_id="C1C2C3E7",
                nameplate_serial=f"SN-HISTN-{base['suffix']}",
                medium="cold_water",
                request_id=f"reg-histn-{base['suffix']}",
                reason="register-histn",
                wmbus_version=0x1A,
                wmbus_type=0x07,
            )
            become(conn, None)
            hist_old_inst = conn.execute(
                """
                INSERT INTO meter_installations (
                    meter_id, apartment_id, location, display_name, display_order,
                    installed_at, initial_value, reason, created_by
                )
                VALUES (%s, %s, NULL, NULL, NULL, %s, 0, %s, %s)
                RETURNING id
                """,
                (
                    meter_hist_old,
                    base["apartment_b"],
                    datetime(2026, 5, 1, 0, 0, tzinfo=PRAGUE),
                    "hist-null-display",
                    base["user_id"],
                ),
            ).fetchone()[0]
            become(conn, "sjv_api")
            before_hist = conn.execute(
                "SELECT count(*) FROM meter_installations"
            ).fetchone()[0]
            expect_registry(
                "invalid_display_name",
                replace_meter,
                conn,
                old_meter_id=meter_hist_old,
                new_meter_id=meter_hist_new,
                performed_at=datetime(2026, 12, 20, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-null-display",
                final_value=5,
                initial_value=0,
                request_id=f"rep-null-display-{base['suffix']}",
                created_by=base["user_id"],
            )
            expect_registry(
                "invalid_display_order",
                replace_meter,
                conn,
                old_meter_id=meter_hist_old,
                new_meter_id=meter_hist_new,
                performed_at=datetime(2026, 12, 20, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-jen-nazev",
                final_value=5,
                initial_value=0,
                request_id=f"rep-null-name-only-{base['suffix']}",
                created_by=base["user_id"],
                display_name="studená voda",
            )
            expect_registry(
                "invalid_display_name",
                replace_meter,
                conn,
                old_meter_id=meter_hist_old,
                new_meter_id=meter_hist_new,
                performed_at=datetime(2026, 12, 20, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-jen-poradi",
                final_value=5,
                initial_value=0,
                request_id=f"rep-null-order-only-{base['suffix']}",
                created_by=base["user_id"],
                display_order=4,
            )
            hist_still = conn.execute(
                """
                SELECT display_name, display_order, removed_at
                  FROM meter_installations
                 WHERE id = %s
                """,
                (hist_old_inst,),
            ).fetchone()
            after_hist_fail = conn.execute(
                "SELECT count(*) FROM meter_installations"
            ).fetchone()[0]
            if hist_still != (None, None, None) or after_hist_fail != before_hist:
                fail("incomplete historical replacement left a partial write")
            print("PASS replacement of historical NULL display requires both values")

            req_hist_ok = f"rep-null-display-ok-{base['suffix']}"
            replaced_hist = replace_meter(
                conn,
                old_meter_id=meter_hist_old,
                new_meter_id=meter_hist_new,
                performed_at=datetime(2026, 12, 21, 12, 0, tzinfo=PRAGUE),
                performed_by="Servis XY",
                reason="vymena-doplnene-oznaceni",
                final_value=5,
                initial_value=0,
                request_id=req_hist_ok,
                created_by=base["user_id"],
                display_name="studená voda",
                display_order=4,
            )
            hist_closed = conn.execute(
                """
                SELECT display_name, display_order, removed_at IS NOT NULL
                  FROM meter_installations
                 WHERE id = %s
                """,
                (hist_old_inst,),
            ).fetchone()
            hist_opened = conn.execute(
                """
                SELECT display_name, display_order
                  FROM meter_installations
                 WHERE id = %s
                """,
                (replaced_hist["new_installation_id"],),
            ).fetchone()
            hist_audit = conn.execute(
                """
                SELECT before, after
                  FROM audit_logs
                 WHERE action = 'meter.replace' AND request_id = %s
                """,
                (req_hist_ok,),
            ).fetchone()
            if hist_closed != (None, None, True):
                fail("historical NULL display installation was rewritten")
            if hist_opened != ("studená voda", 4):
                fail("replacement did not store the explicitly supplied display values")
            if (
                hist_audit is None
                or hist_audit[0] is not None
                or not isinstance(hist_audit[1], dict)
                or hist_audit[1].get("old_display_name") is not None
                or hist_audit[1].get("new_display_name") != "studená voda"
                or hist_audit[1].get("new_display_order") != 4
            ):
                fail("historical NULL display replacement was not audited")
            print("PASS replacement can supply missing historical display values")

            become(conn, None)
            expect_display_name_check(conn, inst_disp_a, None, True)
            expect_display_name_check(conn, inst_disp_a, "studená voda", True)
            expect_display_name_check(conn, inst_disp_a, "  topení 1\t", True)
            expect_display_name_check(conn, inst_disp_a, "", False)
            expect_display_name_check(conn, inst_disp_a, "   ", False)
            expect_display_name_check(conn, inst_disp_a, "\t\t", False)
            expect_display_name_check(conn, inst_disp_a, " \t\n\r", False)
            become(conn, "sjv_api")
            print("PASS display_name CHECK requires a non-whitespace character")

            expect_sqlstate(conn, "sjv_api", "SELECT aes_key_enc FROM meter_aes_keys", "42501")
            expect_sqlstate(conn, "sjv_api", "SELECT aes_key_fingerprint FROM meters", "42501")
            expect_sqlstate(conn, "sjv_api", "SELECT * FROM meters", "42501")
            expect_sqlstate(
                conn,
                "sjv_api",
                "UPDATE meters SET note = 'nope' WHERE id = %s",
                "42501",
                (meter_a,),
            )
            expect_sqlstate(
                conn,
                "sjv_api",
                "DELETE FROM meters WHERE id = %s",
                "42501",
                (meter_a,),
            )
            expect_denied(conn, "sjv_api", "UPDATE audit_logs SET reason = 'nope'")
            expect_denied(conn, "sjv_api", "DELETE FROM audit_logs")
            print("PASS sjv_api cannot read AES, change meters or rewrite audit")

            expect_sqlstate(conn, "sjv_collector", "SELECT aes_key_enc FROM meter_aes_keys", "42501")
            expect_sqlstate(conn, "sjv_collector", "SELECT aes_key_fingerprint FROM meters", "42501")
            expect_sqlstate(
                conn,
                "sjv_collector",
                "INSERT INTO meters (meter_key, medium, status, wmbus_id) "
                "VALUES (decode('aa000000000000bb', 'hex'), 'cold_water', 'active', 'ddeeff00')",
                "42501",
            )
            expect_sqlstate(
                conn,
                "sjv_collector",
                "INSERT INTO meter_external_ids (meter_id, source_stream_id, external_id) "
                "VALUES (%s, %s, %s)",
                "42501",
                (meter_a, base["nameplate_id"], f"SN-COL-{base['suffix']}"),
            )
            expect_sqlstate(
                conn,
                "sjv_collector",
                "INSERT INTO meter_installations ("
                "meter_id, apartment_id, installed_at, initial_value, reason"
                ") VALUES (%s, %s, timestamptz '2026-12-02 00:00:00+01', 0, 'collector')",
                "42501",
                (meter_b, base["apartment_id"]),
            )
            expect_sqlstate(
                conn,
                "sjv_collector",
                "SELECT meter_id FROM sjv_registry_lock_meters(ARRAY[%s]::bigint[])",
                "42501",
                (meter_a,),
            )
            become(conn, "sjv_collector")
            try:
                expect_registry(
                    "permission_denied",
                    register_meter,
                    conn,
                    manufacturer_code="KAM",
                    wmbus_id="E1B2C3D4",
                    nameplate_serial=f"SN-COLREG-{base['suffix']}",
                    medium="cold_water",
                    request_id=f"reg-col-{base['suffix']}",
                    reason="collector-denied",
                    wmbus_version=1,
                    wmbus_type=7,
                )
            finally:
                become(conn, "sjv_api")
            print("PASS sjv_collector cannot change registry or read AES")

            become(conn, None)
            expect_sqlstate(conn, "sjv_readonly", "SELECT aes_key_enc FROM meter_aes_keys", "42501")
            expect_sqlstate(conn, "sjv_readonly", "SELECT aes_key_fingerprint FROM meters", "42501")
            expect_sqlstate(conn, "sjv_readonly", "SELECT * FROM meters", "42501")
            visible = None
            with conn.transaction():
                conn.execute("SET LOCAL ROLE sjv_readonly")
                visible = conn.execute(
                    "SELECT id, wmbus_id FROM meters WHERE id = %s",
                    (meter_a,),
                ).fetchone()
            if visible is None or visible[0] != meter_a:
                fail("sjv_readonly cannot read non-secret meter columns")
            print("PASS sjv_readonly cannot see AES")

            print("PASS sjv_registry_db_tests")
    finally:
        kek_dir.cleanup()


if __name__ == "__main__":
    main()
