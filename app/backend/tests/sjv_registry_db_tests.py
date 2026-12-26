"""Isolated PostgreSQL checks for sjv_registry operations.

Runs as the isolated bootstrap connection. Application-role denials use
SET ROLE. Throwaway AES/KEK material stays in this process and a temporary
file; it is never printed.
"""

import os
import pathlib
import tempfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import psycopg

from sjv_keys.meter_key import decrypt_meter_key, load_kek
from sjv_registry import (
    RegistryError,
    install_meter,
    register_meter,
    remove_meter,
    replace_meter,
)

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
HEAD = "0032_building_entrances"
AES_KEY = b"SJVMETERKEY12345"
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
    if "aes_key_enc" in lowered:
        fail("audit text mentions aes_key_enc")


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

            base = seed(conn)
            conn.commit()
            kek = str(kek_path)
            # 8 hex chars from the seed suffix so this meter does not reuse
            # leftover wmbus_id values from earlier isolated tests.
            meter_a_wmbus_id = f"{int(base['suffix']):x}"[-8:].rjust(8, "0")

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
                request_id=req_a,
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
                SELECT manufacturer_code, wmbus_id, model, medium, aes_key_enc,
                       aes_key_fingerprint, meter_key
                  FROM meters
                 WHERE id = %s
                """,
                (meter_a,),
            ).fetchone()
            if stored[0].strip() != "KAM" or stored[1].strip() != meter_a_wmbus_id:
                fail("registered radio identity mismatch")
            if stored[2] != "V200" or stored[3] != "cold_water":
                fail("registered metadata mismatch")
            if stored[4] is None or stored[4] == AES_KEY or AES_KEY in stored[4]:
                fail("plaintext AES stored in meters.aes_key_enc")
            if stored[5] is not None:
                fail("aes_key_fingerprint was written")
            if decrypt_meter_key(load_kek(kek_path), stored[4]) != AES_KEY:
                fail("wrapped AES did not round-trip")
            if stored[6] is None or len(bytes(stored[6])) != 6:
                fail("registered meter_key is not 6 bytes")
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
            for row in audit_blob(conn, req_a):
                for field in row:
                    if isinstance(field, str):
                        assert_no_secret(field)
                if row[4] != req_a:
                    fail("audit request_id mismatch")
            print("PASS register meter with nameplate and wrapped AES")

            before_meters = conn.execute("SELECT count(*) FROM meters").fetchone()[0]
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
            if after_meters != before_meters:
                fail("duplicate nameplate left a meters row")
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
            )
            print("PASS install and second open installation rejected")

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
                SELECT removed_at IS NOT NULL, final_value
                  FROM meter_installations
                 WHERE id = %s
                """,
                (inst_a,),
            ).fetchone()
            if history is None or history[0] is not True:
                fail("removal did not close the installation")
            if history[1] != Decimal("12.5"):
                fail("removal stored a different final_value")
            if conn.execute("SELECT count(*) FROM meters WHERE id = %s", (meter_a,)).fetchone()[0] != 1:
                fail("removal deleted the meter")
            print("PASS remove keeps installation history")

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
            old_aes = conn.execute(
                "SELECT aes_key_enc FROM meters WHERE id = %s", (meter_a,)
            ).fetchone()[0]
            new_aes = conn.execute(
                "SELECT aes_key_enc FROM meters WHERE id = %s", (meter_b,)
            ).fetchone()[0]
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
            print("PASS replacement atomic; AES not transferred; shared request_id")

            expect_sqlstate(conn, "sjv_api", "SELECT aes_key_enc FROM meters", "42501")
            expect_sqlstate(conn, "sjv_api", "SELECT * FROM meters", "42501")
            expect_sqlstate(
                conn,
                "sjv_api",
                "INSERT INTO meters (meter_key, medium, status, wmbus_id) "
                "VALUES (decode('aa000000000000aa', 'hex'), 'cold_water', 'active', 'ccddeeff')",
                "42501",
            )
            conn.execute("SET ROLE sjv_api")
            conn.commit()
            try:
                expect_registry(
                    "permission_denied",
                    register_meter,
                    conn,
                    manufacturer_code="KAM",
                    wmbus_id="C1B2C3D4",
                    nameplate_serial=f"SN-API-{base['suffix']}",
                    medium="cold_water",
                    request_id=f"reg-api-{base['suffix']}",
                    reason="api-denied",
                    wmbus_version=1,
                    wmbus_type=7,
                )
            finally:
                conn.execute("RESET ROLE")
                conn.commit()
            print("PASS sjv_api currently cannot read AES or write meters")

            expect_sqlstate(conn, "sjv_collector", "SELECT aes_key_enc FROM meters", "42501")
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
            conn.execute("SET ROLE sjv_collector")
            conn.commit()
            try:
                expect_registry(
                    "permission_denied",
                    register_meter,
                    conn,
                    manufacturer_code="KAM",
                    wmbus_id="D1B2C3D4",
                    nameplate_serial=f"SN-COLREG-{base['suffix']}",
                    medium="cold_water",
                    request_id=f"reg-col-{base['suffix']}",
                    reason="collector-denied",
                    wmbus_version=1,
                    wmbus_type=7,
                )
            finally:
                conn.execute("RESET ROLE")
                conn.commit()
            print("PASS sjv_collector cannot change registry or read AES")

            expect_sqlstate(conn, "sjv_readonly", "SELECT aes_key_enc FROM meters", "42501")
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
