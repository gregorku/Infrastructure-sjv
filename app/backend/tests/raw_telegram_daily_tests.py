"""Isolated checks for R39 M2 raw_telegram_daily (schema, uniqueness, grants)."""


import psycopg

from isolated_database_url import isolated_schema_url

URL = isolated_schema_url(("sjv_t_raw_daily", "sjv_t_raw_daily_r"))

FRAME_A = bytes.fromhex("aabbccddeeff001122334455")
FRAME_B = bytes.fromhex("00112233445566778899aabb")
FRAME_C = bytes.fromhex("deadbeefcafebabe01234567")
HASH_A = bytes.fromhex("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
HASH_B = bytes.fromhex("bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
HASH_C = bytes.fromhex("cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc")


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
            fail(f"statement as {role} raised {exc.sqlstate}, expected {sqlstate}: {exc}")
        return
    fail(f"statement as {role} was allowed")


def seed_meters(conn):
    conn.execute(
        "INSERT INTO meters (meter_key, medium, status) "
        "VALUES (decode('ddeeff0011aa0101', 'hex'), 'cold_water', 'active')"
    )
    conn.execute(
        "INSERT INTO meters (meter_key, medium, status) "
        "VALUES (decode('ddeeff0011aa0102', 'hex'), 'cold_water', 'active')"
    )
    meter_a = conn.execute(
        "SELECT id FROM meters WHERE meter_key = decode('ddeeff0011aa0101', 'hex')"
    ).fetchone()[0]
    meter_b = conn.execute(
        "SELECT id FROM meters WHERE meter_key = decode('ddeeff0011aa0102', 'hex')"
    ).fetchone()[0]
    return meter_a, meter_b


def ensure_raw_partition(conn, anchor_at):
    month = conn.execute(
        "SELECT date_trunc('month', %s::timestamptz AT TIME ZONE 'UTC')::date",
        (anchor_at,),
    ).fetchone()[0]
    conn.execute("SELECT sjv_ensure_raw_telegram_partition(%s)", (month,))
    return month


def insert_raw(conn, meter_id, frame, frame_hash, access_number, time_source, anchor_at):
    month = ensure_raw_partition(conn, anchor_at)
    row = conn.execute(
        """
        INSERT INTO raw_telegrams (
            partition_month, meter_id, access_number, canonical_frame, frame_hash,
            anchor_at, time_source, first_server_received_at, decode_status
        )
        VALUES (
            %s, %s, %s, %s, %s,
            %s::timestamptz, %s, %s::timestamptz, 'pending'
        )
        RETURNING id, partition_month
        """,
        (
            month,
            meter_id,
            access_number,
            frame,
            frame_hash,
            anchor_at,
            time_source,
            anchor_at,
        ),
    ).fetchone()
    return row[0], row[1]


def insert_daily(
    conn,
    meter_id,
    day,
    frame,
    frame_hash,
    access_number,
    time_source,
    anchor_at,
    source_id,
    source_month,
    capture_device_ids=None,
    original_frame=None,
    frame_format="B",
    crc_included=True,
):
    if original_frame is None:
        original_frame = frame
    conn.execute(
        """
        INSERT INTO raw_telegram_daily (
            meter_id, day, canonical_frame, frame_hash, access_number, time_source,
            anchor_at, first_server_received_at, source_raw_telegram_id,
            source_partition_month, capture_device_ids,
            original_frame, frame_format, crc_included
        )
        VALUES (
            %s, %s::date, %s, %s, %s, %s,
            %s::timestamptz, %s::timestamptz, %s, %s, %s,
            %s, %s, %s
        )
        """,
        (
            meter_id,
            day,
            frame,
            frame_hash,
            access_number,
            time_source,
            anchor_at,
            anchor_at,
            source_id,
            source_month,
            capture_device_ids,
            original_frame,
            frame_format,
            crc_included,
        ),
    )


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != ("0043_decode_d5_allowlist",):
            fail(f"alembic version is {version}")
        print("PASS alembic head 0043_decode_d5_allowlist")

        exists = conn.execute(
            "SELECT 1 FROM pg_class "
            "WHERE relname = 'raw_telegram_daily' AND relkind = 'r'"
        ).fetchone()
        if exists is None:
            fail("raw_telegram_daily missing")
        print("PASS table exists")

        owner = conn.execute(
            "SELECT relowner::regrole::text FROM pg_class "
            "WHERE relname = 'raw_telegram_daily'"
        ).fetchone()[0]
        if owner != "sjv_owner":
            fail(f"owner is {owner}")
        print("PASS owner sjv_owner")

        pk = conn.execute(
            """
            SELECT array_agg(a.attname::text ORDER BY a.attnum)
            FROM pg_index AS i
            JOIN pg_attribute AS a
              ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey)
            JOIN pg_class AS c ON c.oid = i.indrelid
            WHERE c.relname = 'raw_telegram_daily' AND i.indisprimary
            """
        ).fetchone()[0]
        if pk != ["meter_id", "day"]:
            fail(f"primary key wrong: {pk}")
        print("PASS primary key (meter_id, day)")

        # raw_telegrams parent still partitioned; daily is a plain table.
        raw_kind = conn.execute(
            "SELECT relkind FROM pg_class WHERE relname = 'raw_telegrams'"
        ).fetchone()[0]
        if raw_kind != "p":
            fail(f"raw_telegrams partitioning changed: relkind={raw_kind}")
        print("PASS raw_telegrams still partitioned")

        meter_a, meter_b = seed_meters(conn)
        # Alembic creates raw_telegrams partitions only for the current UTC
        # month and the next three months. Keep the fixture timestamps and
        # create the December 2026 partition before the first INSERT.
        for anchor_at in (
            "2026-12-01 10:15:00+01",
            "2026-12-02 11:00:00+01",
            "2026-12-01 12:00:00+01",
            "2026-12-15 09:30:00+01",
        ):
            ensure_raw_partition(conn, anchor_at)
        raw_a1, month_a1 = insert_raw(
            conn,
            meter_a,
            FRAME_A,
            HASH_A,
            7,
            "boot_epoch",
            "2026-12-01 10:15:00+01",
        )
        raw_a2, month_a2 = insert_raw(
            conn,
            meter_a,
            FRAME_B,
            HASH_B,
            8,
            "device_clock",
            "2026-12-02 11:00:00+01",
        )
        raw_b1, month_b1 = insert_raw(
            conn,
            meter_b,
            FRAME_A,
            HASH_A,
            9,
            "boot_epoch",
            "2026-12-01 12:00:00+01",
        )

        insert_daily(
            conn,
            meter_a,
            "2026-12-01",
            FRAME_A,
            HASH_A,
            7,
            "boot_epoch",
            "2026-12-01 10:15:00+01",
            raw_a1,
            month_a1,
            [101, 102],
        )
        print("PASS insert daily keeper")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO raw_telegram_daily (
                meter_id, day, canonical_frame, frame_hash, access_number, time_source,
                anchor_at, source_raw_telegram_id, source_partition_month,
                original_frame, frame_format, crc_included
            ) VALUES (
                %s, '2026-12-01'::date, %s, %s, 1, 'device_clock',
                timestamptz '2026-12-01 18:00:00+01', %s, %s,
                %s, 'B', true
            )
            """,
            "23505",
            (meter_a, FRAME_B, HASH_B, raw_a2, month_a2, FRAME_B),
        )
        print("PASS unique (meter_id, day)")

        insert_daily(
            conn,
            meter_a,
            "2026-12-02",
            FRAME_B,
            HASH_B,
            8,
            "device_clock",
            "2026-12-02 11:00:00+01",
            raw_a2,
            month_a2,
        )
        days_a = conn.execute(
            "SELECT day::text FROM raw_telegram_daily WHERE meter_id = %s ORDER BY day",
            (meter_a,),
        ).fetchall()
        if days_a != [("2026-12-01",), ("2026-12-02",)]:
            fail(f"same meter different days wrong: {days_a}")
        print("PASS same meter different days")

        insert_daily(
            conn,
            meter_b,
            "2026-12-01",
            FRAME_A,
            HASH_A,
            9,
            "boot_epoch",
            "2026-12-01 12:00:00+01",
            raw_b1,
            month_b1,
        )
        same_day = conn.execute(
            "SELECT meter_id FROM raw_telegram_daily "
            "WHERE day = '2026-12-01'::date ORDER BY meter_id"
        ).fetchall()
        if {row[0] for row in same_day} != {meter_a, meter_b}:
            fail(f"different meters same day wrong: {same_day}")
        print("PASS different meters same day")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO raw_telegram_daily (
                meter_id, day, canonical_frame, frame_hash, time_source,
                anchor_at, source_raw_telegram_id, source_partition_month,
                original_frame, frame_format, crc_included
            ) VALUES (
                999999999, '2026-12-01'::date, %s, %s, 'boot_epoch',
                timestamptz '2026-12-01 10:00:00+01', %s, %s,
                %s, 'B', true
            )
            """,
            "23503",
            (FRAME_A, HASH_A, raw_a1, month_a1, FRAME_A),
        )
        print("PASS FK reject missing meter_id")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO raw_telegram_daily (
                meter_id, day, canonical_frame, frame_hash, time_source,
                anchor_at, source_raw_telegram_id, source_partition_month,
                original_frame, frame_format, crc_included
            ) VALUES (
                %s, '2026-12-03'::date, %s, %s, 'server_only',
                timestamptz '2026-12-03 10:00:00+01', %s, %s,
                %s, 'B', true
            )
            """,
            "23514",
            (meter_a, FRAME_A, HASH_A, raw_a1, month_a1, FRAME_A),
        )
        print("PASS reject server_only time_source")

        loaded = conn.execute(
            """
            SELECT canonical_frame, frame_hash, access_number, time_source,
                   source_raw_telegram_id, source_partition_month, capture_device_ids
            FROM raw_telegram_daily
            WHERE meter_id = %s AND day = '2026-12-01'::date
            """,
            (meter_a,),
        ).fetchone()
        if loaded[0] != FRAME_A:
            fail(f"canonical_frame mismatch: {loaded[0]!r}")
        if loaded[1] != HASH_A:
            fail(f"frame_hash mismatch: {loaded[1]!r}")
        if loaded[2:] != (7, "boot_epoch", raw_a1, month_a1, [101, 102]):
            fail(f"metadata/provenance wrong: {loaded[2:]}")
        joined = conn.execute(
            """
            SELECT r.id
            FROM raw_telegram_daily AS d
            JOIN raw_telegrams AS r
              ON r.id = d.source_raw_telegram_id
             AND r.partition_month = d.source_partition_month
            WHERE d.meter_id = %s AND d.day = '2026-12-01'::date
            """,
            (meter_a,),
        ).fetchone()
        if joined != (raw_a1,):
            fail(f"source join failed: {joined}")
        print("PASS binary frame and source provenance")

        for role in ("sjv_readonly", "sjv_api"):
            with conn.transaction():
                conn.execute(f"SET LOCAL ROLE {role}")
                conn.execute("SELECT count(*) FROM raw_telegram_daily").fetchone()
        print("PASS SELECT for readonly/api")

        dml = (
            "INSERT INTO raw_telegram_daily ("
            "meter_id, day, canonical_frame, frame_hash, time_source, "
            "anchor_at, source_raw_telegram_id, source_partition_month, "
            "original_frame, frame_format, crc_included"
            f") VALUES ({meter_b}, '2026-12-05'::date, "
            f"decode('{FRAME_A.hex()}', 'hex'), decode('{HASH_A.hex()}', 'hex'), "
            f"'boot_epoch', timestamptz '2026-12-05 10:00:00+01', {raw_b1}, "
            f"DATE '{month_b1}', decode('{FRAME_A.hex()}', 'hex'), 'B', true)"
        )
        for role in (
            "sjv_collector",
            "sjv_api",
            "sjv_worker",
            "sjv_maintenance",
            "sjv_readonly",
        ):
            expect_sqlstate(conn, role, dml, "42501")
            expect_sqlstate(
                conn,
                role,
                "UPDATE raw_telegram_daily SET access_number = 1",
                "42501",
            )
            expect_sqlstate(
                conn,
                role,
                "DELETE FROM raw_telegram_daily",
                "42501",
            )
        print("PASS direct DML denied for application roles")

        # No meter_key column (Q2 — identity only via meter_id).
        has_meter_key = conn.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'raw_telegram_daily'
              AND column_name = 'meter_key'
            """
        ).fetchone()
        if has_meter_key is not None:
            fail("raw_telegram_daily must not have meter_key")
        print("PASS no meter_key column")

        # Independence: daily keeper survives deletion of its soft-provenance raw row.
        conn.execute(
            "INSERT INTO meters (meter_key, medium, status) "
            "VALUES (decode('ddeeff0011aa0103', 'hex'), 'cold_water', 'active')"
        )
        meter_c = conn.execute(
            "SELECT id FROM meters WHERE meter_key = decode('ddeeff0011aa0103', 'hex')"
        ).fetchone()[0]
        raw_c, month_c = insert_raw(
            conn,
            meter_c,
            FRAME_C,
            HASH_C,
            11,
            "device_clock",
            "2026-12-15 09:30:00+01",
        )
        insert_daily(
            conn,
            meter_c,
            "2026-12-15",
            FRAME_C,
            HASH_C,
            11,
            "device_clock",
            "2026-12-15 09:30:00+01",
            raw_c,
            month_c,
            [201],
        )
        snapshot = conn.execute(
            """
            SELECT canonical_frame, frame_hash, access_number, time_source,
                   anchor_at, first_server_received_at,
                   source_raw_telegram_id, source_partition_month, capture_device_ids
            FROM raw_telegram_daily
            WHERE meter_id = %s AND day = '2026-12-15'::date
            """,
            (meter_c,),
        ).fetchone()
        if snapshot is None:
            fail("independence daily row missing before raw delete")
        source_exists = conn.execute(
            """
            SELECT 1 FROM raw_telegrams
            WHERE id = %s AND partition_month = %s
            """,
            (snapshot[6], snapshot[7]),
        ).fetchone()
        if source_exists is None:
            fail("soft provenance did not resolve to raw_telegrams before delete")
        if (snapshot[6], snapshot[7]) != (raw_c, month_c):
            fail(f"soft provenance mismatch: {snapshot[6:8]} vs {(raw_c, month_c)}")

        deleted = conn.execute(
            """
            DELETE FROM raw_telegrams
            WHERE id = %s AND partition_month = %s
            RETURNING id, partition_month
            """,
            (raw_c, month_c),
        ).fetchone()
        if deleted != (raw_c, month_c):
            fail(f"raw delete did not remove expected row: {deleted}")
        still_raw = conn.execute(
            """
            SELECT count(*) FROM raw_telegrams
            WHERE id = %s AND partition_month = %s
            """,
            (raw_c, month_c),
        ).fetchone()[0]
        if still_raw != 0:
            fail(f"raw source still present after DELETE: count={still_raw}")

        after = conn.execute(
            """
            SELECT canonical_frame, frame_hash, access_number, time_source,
                   anchor_at, first_server_received_at,
                   source_raw_telegram_id, source_partition_month, capture_device_ids
            FROM raw_telegram_daily
            WHERE meter_id = %s AND day = '2026-12-15'::date
            """,
            (meter_c,),
        ).fetchone()
        if after is None:
            fail("raw_telegram_daily row disappeared after raw delete")
        if after != snapshot:
            fail(f"daily row changed after raw delete: before={snapshot!r} after={after!r}")
        if after[0] != FRAME_C or after[1] != HASH_C:
            fail("canonical_frame/frame_hash changed after raw delete")
        dangling_join = conn.execute(
            """
            SELECT count(*)
            FROM raw_telegram_daily AS d
            JOIN raw_telegrams AS r
              ON r.id = d.source_raw_telegram_id
             AND r.partition_month = d.source_partition_month
            WHERE d.meter_id = %s AND d.day = '2026-12-15'::date
            """,
            (meter_c,),
        ).fetchone()[0]
        if dangling_join != 0:
            fail("JOIN unexpectedly found raw after DELETE")
        print("PASS daily survives raw_telegrams DELETE with unchanged frame copy")

        print("PASS raw_telegram_daily M2 suite")


if __name__ == "__main__":
    main()
