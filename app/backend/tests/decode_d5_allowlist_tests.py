"""Isolated PostgreSQL checks for the D5 allowlist and AES path.

These tests use throwaway envelopes only. They do not load a KEK, do not
decrypt a meter key and do not connect to production.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import psycopg

from isolated_database_url import isolated_schema_url
from sjv_ingest.wmbus_frame import access_number_from_canonical_frame
from sjv_keys.lookup import (
    MeterAesLookupError,
    lookup_decode_d5_meter_aes_key_enc,
    lookup_meter_aes_key_enc,
)

URL = isolated_schema_url(("sjv_t_d5_acl", "sjv_t_d5_acl_r"))
HEAD = "0043_decode_d5_allowlist"
ENVELOPE = bytes([1]) + bytes(44)
MONTH_2026 = date(2026, 12, 1)
MONTH_2027 = date(2027, 1, 1)
CAPTURE_2026 = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
CAPTURE_2027 = datetime(2027, 1, 15, 12, 0, tzinfo=timezone.utc)
D5_FORBIDDEN_TABLES = (
    ("raw_telegrams", "decode_status"),
    ("meters", "status"),
    ("meter_aes_keys", "validity_origin"),
    ("decode_queue", "raw_telegram_id"),
    ("meter_readings", "meter_id"),
    ("reading_provenance", "reading_id"),
    ("meter_hca_telegram_frames", "meter_id"),
    ("meter_hca_telegram_snapshots", "meter_id"),
    ("meter_hca_monthly_history", "meter_id"),
    ("sjv_decode_d5_telegram_allowlist", "meter_id"),
)
D5_FUNCTIONS = (
    "public.sjv_decode_d5_load_telegram(bigint)",
    "public.sjv_decode_d5_aes_key_for_raw_telegram(bigint,date)",
)


def fail(message):
    raise SystemExit(message)


class UnexpectedSuccess(Exception):
    pass


def expect_sqlstate(conn, role, statement, sqlstate, params=None, read_only=False):
    try:
        with conn.transaction():
            if read_only:
                conn.execute("SET TRANSACTION READ ONLY")
            if role is not None:
                conn.execute(f"SET LOCAL ROLE {role}")
            if params is None:
                conn.execute(statement)
            else:
                conn.execute(statement, params)
            raise UnexpectedSuccess
    except UnexpectedSuccess:
        fail(f"statement as {role} was allowed")
    except psycopg.Error as exc:
        if exc.sqlstate != sqlstate:
            fail(f"statement as {role} raised {exc.sqlstate}, expected {sqlstate}")
        return


def expect_read_only_write(conn, statement):
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL ROLE sjv_decode_d5")
            read_only = conn.execute(
                "SELECT current_setting('transaction_read_only')"
            ).fetchone()[0]
            if read_only != "on":
                fail(f"D5 transaction_read_only is {read_only!r}, expected 'on'")
            conn.execute(statement)
            raise UnexpectedSuccess
    except UnexpectedSuccess:
        fail("D5 write was allowed in a READ ONLY transaction")
    except psycopg.Error as exc:
        if exc.sqlstate != "25006":
            fail(f"D5 READ ONLY write raised {exc.sqlstate}, expected 25006")
        return


def expect_acl_denied(conn, statement):
    expect_sqlstate(conn, "sjv_decode_d5", statement, "42501", read_only=False)


def expect_lookup(code, function, *args):
    conn = args[0]
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL ROLE sjv_decode_d5")
            function(*args)
    except MeterAesLookupError as exc:
        if exc.code != code:
            fail(f"expected lookup {code}, got {exc.code}")
        return
    except psycopg.Error as exc:
        fail(f"lookup raised SQLSTATE {exc.sqlstate}")
    fail(f"expected lookup error {code}")


def canonical_frame(access_number, fill, ci_field=0x7A):
    frame = bytearray([fill]) * 191
    frame[0] = 190
    frame[10] = ci_field
    if ci_field in (0x72, 0x5B, 0x7C):
        frame[15] = access_number
    else:
        frame[11] = access_number
    return bytes(frame)


def as_d5(conn):
    conn.execute("SET TRANSACTION READ ONLY")
    conn.execute("SET LOCAL ROLE sjv_decode_d5")


def seed_meter(conn, meter_id, wmbus_id, driver):
    meter_key = bytes.fromhex(uuid.uuid4().hex[:16])
    conn.execute(
        """
        INSERT INTO meters (
            id, meter_key, medium, status, driver, wmbus_id, manufacturer_code
        ) VALUES (%s, %s, 'heat_cost_allocator', 'active', %s, %s, 'SON')
        """,
        (meter_id, meter_key, driver, wmbus_id),
    )
    return meter_key


def seed_telegram(conn, raw_id, month, meter_id, meter_key, frame, access_number, captured_at):
    conn.execute("SELECT sjv_ensure_raw_telegram_partition(%s)", (month,))
    conn.execute(
        "SELECT sjv_create_month_partition('ingest_payloads'::regclass, %s)",
        (month,),
    )
    conn.execute(
        "SELECT sjv_create_month_partition('ingest_receipts'::regclass, %s)",
        (month,),
    )
    stamp = uuid.uuid4().hex[:10]
    conn.execute(
        "INSERT INTO devices (code, kind, status) VALUES (%s, 'esp32', 'active')",
        (f"ESP-D5-{stamp}",),
    )
    device_id = conn.execute(
        "SELECT id FROM devices WHERE code = %s",
        (f"ESP-D5-{stamp}",),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO ingest_sources (code, kind, device_id) VALUES (%s, 'device', %s)",
        (f"src-d5-{stamp}", device_id),
    )
    source_id = conn.execute(
        "SELECT id FROM ingest_sources WHERE code = %s",
        (f"src-d5-{stamp}",),
    ).fetchone()[0]
    payload_id = conn.execute(
        """
        INSERT INTO ingest_payloads (
            partition_month, ingest_source_id, transport, received_at,
            content_kind, payload, origin
        ) VALUES (%s, %s, 'mqtt', %s, 'wmbus_frame', %s, 'received')
        RETURNING id
        """,
        (month, source_id, captured_at, b"d5-capture-" + stamp.encode()),
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO raw_telegrams (
            id, partition_month, meter_key, meter_id, access_number, ci_field,
            canonical_frame, frame_hash, normalizer_version, anchor_at,
            time_source, first_server_received_at, receipt_count, decode_status
        ) VALUES (
            %s, %s, %s, %s, %s, %s,
            %s, sha256(%s), 'd5-test', %s,
            'boot_epoch', %s, 1, 'pending'
        )
        """,
        (
            raw_id,
            month,
            meter_key,
            meter_id,
            access_number,
            frame[10],
            frame,
            frame,
            captured_at,
            captured_at,
        ),
    )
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
            %s, %s, %s, 'boot_epoch', 25
        )
        """,
        (
            month,
            captured_at,
            payload_id,
            month,
            bytes([raw_id % 256]) * 32,
            source_id,
            device_id,
            raw_id,
            month,
            captured_at,
        ),
    )


def insert_documented_key(conn, meter_id, valid_from, valid_to=None):
    conn.execute(
        """
        INSERT INTO meter_aes_keys (
            meter_id, aes_key_enc, valid_from, valid_to,
            validity_certainty, validity_origin, replay_mac
        ) VALUES (%s, %s, %s, %s, 'documented', 'documented', NULL)
        """,
        (meter_id, ENVELOPE, valid_from, valid_to),
    )


def snapshot_counts(conn):
    return conn.execute(
        """
        SELECT
            (SELECT count(*) FROM raw_telegrams),
            (SELECT count(*) FROM decode_queue),
            (SELECT count(*) FROM meter_readings),
            (SELECT count(*) FROM reading_provenance),
            (SELECT count(*) FROM meter_hca_telegram_frames),
            (SELECT count(*) FROM meter_hca_telegram_snapshots),
            (SELECT count(*) FROM meter_hca_monthly_history),
            (SELECT count(*) FROM meter_aes_keys),
            (SELECT count(*) FROM sjv_decode_d5_telegram_allowlist)
        """
    ).fetchone()


def sql_access_number(conn, frame):
    return conn.execute(
        "SELECT public.sjv_decode_d5_access_number(%s)",
        (frame,),
    ).fetchone()[0]


def expect_access_number_match(conn, frame, expected):
    sql_value = sql_access_number(conn, frame)
    python_value = access_number_from_canonical_frame(frame)
    if expected is None:
        if sql_value is not None:
            fail(f"SQL access number for incomplete frame is {sql_value}, expected NULL")
        if python_value != -1:
            fail(f"Python access number for incomplete frame is {python_value}, expected -1")
        return
    if sql_value != expected:
        fail(f"SQL access number is {sql_value}, expected {expected}")
    if python_value != expected:
        fail(f"Python access number is {python_value}, expected {expected}")
    if sql_value != python_value:
        fail(f"SQL access number {sql_value} differs from Python {python_value}")


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"expected alembic head {HEAD}, got {version}")
        print(f"PASS alembic head {HEAD}")

        long_72 = canonical_frame(13, 0x11, 0x72)
        long_5b = canonical_frame(13, 0x11, 0x5B)
        long_7c = canonical_frame(13, 0x11, 0x7C)
        short_ci = canonical_frame(13, 0x11, 0x7A)
        expect_access_number_match(conn, long_72, 13)
        expect_access_number_match(conn, long_5b, 13)
        expect_access_number_match(conn, long_7c, 13)
        expect_access_number_match(conn, short_ci, 13)
        expect_access_number_match(conn, long_72[:15], None)
        expect_access_number_match(conn, short_ci[:11], None)
        print("PASS SQL ACC parser matches the Python parser on synthetic frames")

        meter_key = seed_meter(conn, 75, "21771942", "sontex868")
        other_key = seed_meter(conn, 76, "21771943", "sontex868")
        seed_telegram(
            conn, 3082, MONTH_2026, 75, meter_key, canonical_frame(13, 0x11), 13, CAPTURE_2026
        )
        seed_telegram(
            conn, 7447, MONTH_2027, 75, meter_key, canonical_frame(22, 0x22), 22, CAPTURE_2027
        )
        seed_telegram(
            conn,
            9001,
            MONTH_2026,
            75,
            meter_key,
            canonical_frame(13, 0x33),
            13,
            CAPTURE_2026 + timedelta(hours=1),
        )
        conn.execute(
            """
            INSERT INTO meter_aes_keys (
                meter_id, aes_key_enc, valid_from, valid_to,
                validity_certainty, validity_origin, replay_mac
            ) VALUES (75, %s, NULL, NULL, 'undocumented', 'migrated', NULL)
            """,
            (ENVELOPE,),
        )
        print("PASS isolated D5 fixtures use throwaway envelopes only")

        expect_lookup(
            "undocumented_validity",
            lookup_decode_d5_meter_aes_key_enc,
            conn,
            3082,
            MONTH_2026,
        )
        print("PASS D5 cannot obtain a key with undocumented validity")

        conn.execute(
            """
            UPDATE meter_aes_keys
               SET validity_certainty = 'documented',
                   valid_from = %s,
                   validity_origin = 'documented'
             WHERE meter_id = 75
            """,
            (datetime(2026, 1, 1, tzinfo=timezone.utc),),
        )

        with conn.transaction():
            as_d5(conn)
            loaded_3082 = conn.execute(
                "SELECT raw_telegram_id, meter_id, access_number, driver, wmbus_id "
                "FROM public.sjv_decode_d5_load_telegram(3082)"
            ).fetchone()
            loaded_7447 = conn.execute(
                "SELECT raw_telegram_id, meter_id, access_number, driver, wmbus_id "
                "FROM public.sjv_decode_d5_load_telegram(7447)"
            ).fetchone()
            key_3082 = lookup_decode_d5_meter_aes_key_enc(conn, 3082, MONTH_2026)
            key_7447 = lookup_decode_d5_meter_aes_key_enc(conn, 7447, MONTH_2027)
        if loaded_3082 != (3082, 75, 13, "sontex868", "21771942"):
            fail(f"D5 load of 3082 returned {loaded_3082}")
        if loaded_7447 != (7447, 75, 22, "sontex868", "21771942"):
            fail(f"D5 load of 7447 returned {loaded_7447}")
        if bytes(key_3082["aes_key_enc"]) != ENVELOPE or bytes(key_7447["aes_key_enc"]) != ENVELOPE:
            fail("D5 lookup did not return the throwaway envelope")
        print("PASS D5 can obtain the envelope for telegram 3082")
        print("PASS D5 can obtain the envelope for telegram 7447")

        expect_lookup(
            "telegram_not_found",
            lookup_decode_d5_meter_aes_key_enc,
            conn,
            9001,
            MONTH_2026,
        )
        print("PASS D5 cannot obtain a key for another telegram id")

        conn.execute("UPDATE raw_telegrams SET meter_id = 76 WHERE id = 3082")
        expect_lookup(
            "identity_mismatch",
            lookup_decode_d5_meter_aes_key_enc,
            conn,
            3082,
            MONTH_2026,
        )
        conn.execute("UPDATE raw_telegrams SET meter_id = 75 WHERE id = 3082")
        print("PASS D5 cannot obtain a key for the same id with another meter_id")

        expect_lookup(
            "telegram_not_found",
            lookup_decode_d5_meter_aes_key_enc,
            conn,
            3082,
            date(2026, 11, 1),
        )
        print("PASS D5 cannot obtain a key for another partition_month")

        conn.execute("UPDATE meters SET wmbus_id = '00000000' WHERE id = 75")
        expect_lookup(
            "identity_mismatch",
            lookup_decode_d5_meter_aes_key_enc,
            conn,
            3082,
            MONTH_2026,
        )
        conn.execute("UPDATE meters SET wmbus_id = '21771942' WHERE id = 75")
        print("PASS D5 cannot obtain a key for a wrong W-MBus id")

        conn.execute("UPDATE meters SET driver = 'apator08' WHERE id = 75")
        expect_lookup(
            "identity_mismatch",
            lookup_decode_d5_meter_aes_key_enc,
            conn,
            3082,
            MONTH_2026,
        )
        conn.execute("UPDATE meters SET driver = 'sontex868' WHERE id = 75")
        print("PASS D5 cannot obtain a key for a wrong driver")

        conn.execute(
            "UPDATE meter_aes_keys SET valid_to = %s WHERE meter_id = 75 AND valid_to IS NULL",
            (CAPTURE_2026 + timedelta(milliseconds=10),),
        )
        insert_documented_key(
            conn, 75, datetime(2026, 12, 15, 12, 0, 10, tzinfo=timezone.utc)
        )
        expect_lookup(
            "untrusted_capture_time",
            lookup_decode_d5_meter_aes_key_enc,
            conn,
            3082,
            MONTH_2026,
        )
        print("PASS D5 cannot obtain a key when the capture interval is ambiguous")

        before = snapshot_counts(conn)

        membership = conn.execute(
            """
            SELECT granted.rolname
              FROM pg_auth_members AS membership
              JOIN pg_roles AS member ON member.oid = membership.member
              JOIN pg_roles AS granted ON granted.oid = membership.roleid
             WHERE member.rolname = 'sjv_decode_d5'
             ORDER BY granted.rolname
            """
        ).fetchall()
        if membership:
            fail(f"sjv_decode_d5 is a member of other roles: {membership}")
        granted_out = conn.execute(
            """
            SELECT member.rolname
              FROM pg_auth_members AS membership
              JOIN pg_roles AS member ON member.oid = membership.member
              JOIN pg_roles AS granted ON granted.oid = membership.roleid
             WHERE granted.rolname = 'sjv_decode_d5'
             ORDER BY member.rolname
            """
        ).fetchall()
        if granted_out:
            fail(f"sjv_decode_d5 is granted to other roles: {granted_out}")
        print("PASS D5 is a member of no other role")
        print("PASS no other role is a member of D5")

        set_role_targets = conn.execute(
            """
            SELECT rolname
              FROM pg_roles
             WHERE rolname <> 'sjv_decode_d5'
               AND NOT rolsuper
               AND (
                    pg_has_role('sjv_decode_d5', oid, 'MEMBER')
                    OR pg_has_role('sjv_decode_d5', oid, 'SET')
               )
             ORDER BY rolname
            """
        ).fetchall()
        if set_role_targets:
            fail(f"sjv_decode_d5 can gain another role through SET ROLE: {set_role_targets}")
        print("PASS D5 cannot gain privileges through SET ROLE")

        expect_read_only_write(
            conn,
            "UPDATE raw_telegrams SET decode_status = 'decoded' WHERE id = 3082",
        )
        print("PASS D5 READ ONLY transaction rejects writes with SQLSTATE 25006")

        expect_sqlstate(
            conn,
            "sjv_decode_d5",
            "SELECT id FROM raw_telegrams",
            "42501",
            read_only=True,
        )
        expect_sqlstate(conn, "sjv_decode_d5", "SELECT id FROM meters", "42501", read_only=True)
        expect_sqlstate(
            conn,
            "sjv_decode_d5",
            "SELECT aes_key_enc FROM meter_aes_keys",
            "42501",
            read_only=True,
        )
        expect_sqlstate(
            conn,
            "sjv_decode_d5",
            "SELECT raw_telegram_id FROM decode_queue",
            "42501",
            read_only=True,
        )
        expect_sqlstate(
            conn, "sjv_decode_d5", "SELECT id FROM meter_readings", "42501", read_only=True
        )
        expect_sqlstate(
            conn,
            "sjv_decode_d5",
            "SELECT reading_id FROM reading_provenance",
            "42501",
            read_only=True,
        )
        expect_sqlstate(
            conn,
            "sjv_decode_d5",
            "SELECT raw_telegram_id FROM meter_hca_telegram_frames",
            "42501",
            read_only=True,
        )
        print("PASS D5 has no direct SELECT on forbidden tables")

        for table, column in D5_FORBIDDEN_TABLES:
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                allowed = conn.execute(
                    "SELECT has_table_privilege('sjv_decode_d5', %s, %s)",
                    (f"public.{table}", privilege),
                ).fetchone()[0]
                if allowed:
                    fail(
                        f"sjv_decode_d5 {privilege} on {table} is {allowed}, want False"
                    )
            expect_acl_denied(
                conn,
                f"INSERT INTO {table} ({column}) "
                f"SELECT {column} FROM {table} WHERE false",
            )
            expect_acl_denied(
                conn,
                f"UPDATE {table} SET {column} = {column} WHERE false",
            )
            expect_acl_denied(conn, f"DELETE FROM {table} WHERE false")
        print("PASS D5 has no INSERT, UPDATE or DELETE ACL on forbidden tables")

        expect_sqlstate(
            conn,
            "sjv_decode_d5",
            "SELECT public.sjv_meter_aes_key_for_raw_telegram(9001, DATE '2026-12-01')",
            "42501",
            read_only=True,
        )
        print("PASS D5 has no EXECUTE on the general AES lookup")

        direct_execute = conn.execute(
            """
            SELECT proc.oid::regprocedure::text
              FROM pg_proc AS proc
              CROSS JOIN LATERAL aclexplode(proc.proacl) AS acl
             WHERE acl.grantee = 'sjv_decode_d5'::regrole
               AND acl.privilege_type = 'EXECUTE'
             ORDER BY 1
            """
        ).fetchall()
        granted_functions = tuple(sorted(row[0] for row in direct_execute))
        expected_functions = tuple(
            sorted(
                conn.execute("SELECT %s::regprocedure::text", (signature,)).fetchone()[0]
                for signature in D5_FUNCTIONS
            )
        )
        if granted_functions != expected_functions:
            fail(f"sjv_decode_d5 direct EXECUTE grants are {direct_execute}")
        print("PASS D5 has EXECUTE only on the approved D5 functions")

        worker_exec = conn.execute(
            """
            SELECT has_function_privilege(
                'sjv_worker',
                'public.sjv_meter_aes_key_for_raw_telegram(bigint,date)',
                'EXECUTE'
            )
            """
        ).fetchone()[0]
        if worker_exec is not True:
            fail("sjv_worker lost EXECUTE on the general AES lookup")
        with conn.transaction():
            conn.execute("SET LOCAL ROLE sjv_worker")
            worker_row = lookup_meter_aes_key_enc(conn, 9001, MONTH_2026)
        if bytes(worker_row["aes_key_enc"]) != ENVELOPE:
            fail("sjv_worker could not read a non-D5 envelope through the general lookup")
        print("PASS sjv_worker keeps production decode lookup privileges")

        expect_acl_denied(
            conn,
            "UPDATE raw_telegrams SET decode_status = 'decoded' WHERE id = 3082",
        )
        expect_acl_denied(conn, "INSERT INTO decode_queue DEFAULT VALUES")
        after = snapshot_counts(conn)
        if after != before:
            fail(f"D5 checks changed production-like tables: before={before} after={after}")
        print("PASS D5 performs no writes")

        other_meter = conn.execute("SELECT meter_key FROM meters WHERE id = 76").fetchone()
        if other_meter is None or other_key is None:
            fail("second meter fixture is missing")
        print("PASS isolated D5 allowlist checks finished")


if __name__ == "__main__":
    main()
