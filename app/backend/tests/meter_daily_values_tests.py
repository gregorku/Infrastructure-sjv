"""Isolated checks for R39 M1 meter_daily_values (schema, trigger, grants)."""

import os

import psycopg

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)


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


def seed_meters_and_readings(conn):
    conn.execute("INSERT INTO source_streams (code, kind) VALUES ('radio-mdv', 'radio')")
    stream_id = conn.execute(
        "SELECT id FROM source_streams WHERE code = 'radio-mdv'"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO meters (meter_key, medium, status) "
        "VALUES (decode('aabbccddeeff0011', 'hex'), 'cold_water', 'active')"
    )
    conn.execute(
        "INSERT INTO meters (meter_key, medium, status) "
        "VALUES (decode('aabbccddeeff0022', 'hex'), 'cold_water', 'active')"
    )
    meter_a = conn.execute(
        "SELECT id FROM meters WHERE meter_key = decode('aabbccddeeff0011', 'hex')"
    ).fetchone()[0]
    meter_b = conn.execute(
        "SELECT id FROM meters WHERE meter_key = decode('aabbccddeeff0022', 'hex')"
    ).fetchone()[0]

    def insert_reading(meter_id, source_key, quality, reading_kind, superseded=False):
        conn.execute(
            """
            INSERT INTO meter_readings (
                meter_id, source_stream_id, source_key, source_kind,
                reading_kind, quality, primary_value, measured_at, superseded_at
            )
            VALUES (
                %s, %s, %s, 'radio', %s, %s, 12.5,
                timestamptz '2026-12-01 10:00:00+01',
                CASE WHEN %s THEN now() ELSE NULL END
            )
            """,
            (meter_id, stream_id, source_key, reading_kind, quality, superseded),
        )
        return conn.execute(
            "SELECT id FROM meter_readings WHERE source_key = %s",
            (source_key,),
        ).fetchone()[0]

    valid_a = insert_reading(meter_a, "mdv:valid-a", "valid", "cumulative", False)
    valid_b = insert_reading(meter_b, "mdv:valid-b", "valid", "cumulative", False)
    invalid_a = insert_reading(meter_a, "mdv:invalid-a", "invalid", "cumulative", False)
    event_a = insert_reading(meter_a, "mdv:event-a", "valid", "event", False)
    # event kind allows NULL primary_value; cumulative does not — event insert used
    # primary_value anyway which is fine.
    superseded_a = insert_reading(meter_a, "mdv:superseded-a", "valid", "cumulative", True)
    return {
        "meter_a": meter_a,
        "meter_b": meter_b,
        "valid_a": valid_a,
        "valid_b": valid_b,
        "invalid_a": invalid_a,
        "event_a": event_a,
        "superseded_a": superseded_a,
    }


def insert_daily(conn, meter_id, day, reading_id, origin="observed", carried_from=None, quality="valid"):
    conn.execute(
        """
        INSERT INTO meter_daily_values (
            meter_id, day, value, value_origin, quality, source_reading_id,
            carried_from_day, measured_at, computed_at, computation_reason
        )
        VALUES (
            %s, %s::date, 12.5, %s, %s, %s, %s::date,
            timestamptz '2026-12-01 10:00:00+01', now(), 'daily_close'
        )
        """,
        (meter_id, day, origin, quality, reading_id, carried_from),
    )


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != ("0031_ingest_rejections_mqtt_delivery",):
            fail(f"alembic version is {version}")
        print("PASS alembic head 0031_ingest_rejections_mqtt_delivery")

        exists = conn.execute(
            "SELECT 1 FROM pg_class WHERE relname = 'meter_daily_values' AND relkind = 'r'"
        ).fetchone()
        if exists is None:
            fail("meter_daily_values table missing")
        print("PASS table exists")

        owner = conn.execute(
            "SELECT relowner::regrole::text FROM pg_class WHERE relname = 'meter_daily_values'"
        ).fetchone()[0]
        if owner != "sjv_owner":
            fail(f"owner is {owner}")
        print("PASS owner sjv_owner")

        checks = {
            row[0]
            for row in conn.execute(
                """
                SELECT c.conname
                FROM pg_constraint AS c
                WHERE c.conrelid = 'public.meter_daily_values'::regclass
                  AND c.contype = 'c'
                """
            )
        }
        for name in (
            "ck_meter_daily_values_quality",
            "ck_meter_daily_values_value_origin",
            "ck_meter_daily_values_provenance",
            "ck_meter_daily_values_row_version",
        ):
            if name not in checks:
                fail(f"missing check {name}; have {sorted(checks)}")
        print("PASS check constraints")

        idx = conn.execute(
            """
            SELECT 1
            FROM pg_class
            WHERE relname = 'ix_meter_daily_values_source_reading_id'
              AND relkind = 'i'
            """
        ).fetchone()
        if idx is None:
            fail("ix_meter_daily_values_source_reading_id missing")
        print("PASS index source_reading_id")

        trigger = conn.execute(
            """
            SELECT 1 FROM pg_trigger
            WHERE tgname = 'trg_meter_daily_values_reading_ok' AND NOT tgisinternal
            """
        ).fetchone()
        if trigger is None:
            fail("integrity trigger missing")
        print("PASS integrity trigger")

        ids = seed_meters_and_readings(conn)

        insert_daily(conn, ids["meter_a"], "2026-12-01", ids["valid_a"], "observed", None)
        print("PASS valid observed insert")

        insert_daily(
            conn,
            ids["meter_a"],
            "2026-12-02",
            ids["valid_a"],
            "carried_forward",
            "2026-12-01",
        )
        print("PASS valid carried_forward insert")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_daily_values (
                meter_id, day, value, value_origin, quality, source_reading_id,
                computed_at, computation_reason
            ) VALUES (
                %s, '2026-12-03', 1, 'observed', 'valid', %s, now(), 'daily_close'
            )
            """,
            "23514",
            (ids["meter_a"], ids["valid_b"]),
        )
        print("PASS reject other meter_id")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_daily_values (
                meter_id, day, value, value_origin, quality, source_reading_id,
                computed_at, computation_reason
            ) VALUES (
                %s, '2026-12-04', 1, 'observed', 'valid', %s, now(), 'daily_close'
            )
            """,
            "23514",
            (ids["meter_a"], ids["invalid_a"]),
        )
        print("PASS reject quality != valid reading")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_daily_values (
                meter_id, day, value, value_origin, quality, source_reading_id,
                computed_at, computation_reason
            ) VALUES (
                %s, '2026-12-05', 1, 'observed', 'valid', %s, now(), 'daily_close'
            )
            """,
            "23514",
            (ids["meter_a"], ids["event_a"]),
        )
        print("PASS reject non-cumulative reading")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_daily_values (
                meter_id, day, value, value_origin, quality, source_reading_id,
                computed_at, computation_reason
            ) VALUES (
                %s, '2026-12-06', 1, 'observed', 'valid', %s, now(), 'daily_close'
            )
            """,
            "23514",
            (ids["meter_a"], ids["superseded_a"]),
        )
        print("PASS reject superseded reading")

        # Missing reading: BEFORE INSERT trigger §3.1b rejects with check_violation
        # (23514) before FK would raise 23503. Plan requires existence check; SQLSTATE
        # is not prescribed — assert rejection via the integrity trigger.
        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_daily_values (
                meter_id, day, value, value_origin, quality, source_reading_id,
                computed_at, computation_reason
            ) VALUES (
                %s, '2026-12-07', 1, 'observed', 'valid', 999999999, now(), 'daily_close'
            )
            """,
            "23514",
            (ids["meter_a"],),
        )
        print("PASS reject missing reading (trigger 23514)")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_daily_values (
                meter_id, day, value, value_origin, quality, source_reading_id,
                computed_at, computation_reason
            ) VALUES (
                %s, '2026-12-08', 1, 'observed', 'suspect', %s, now(), 'daily_close'
            )
            """,
            "23514",
            (ids["meter_a"], ids["valid_a"]),
        )
        print("PASS reject daily quality != valid")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_daily_values (
                meter_id, day, value, value_origin, quality, source_reading_id,
                carried_from_day, computed_at, computation_reason
            ) VALUES (
                %s, '2026-12-09', 1, 'observed', 'valid', %s, '2026-12-08',
                now(), 'daily_close'
            )
            """,
            "23514",
            (ids["meter_a"], ids["valid_a"]),
        )
        print("PASS reject observed with carried_from_day")

        expect_sqlstate(
            conn,
            None,
            """
            INSERT INTO meter_daily_values (
                meter_id, day, value, value_origin, quality, source_reading_id,
                computed_at, computation_reason
            ) VALUES (
                %s, '2026-12-10', 1, 'carried_forward', 'valid', %s, now(), 'daily_close'
            )
            """,
            "23514",
            (ids["meter_a"], ids["valid_a"]),
        )
        print("PASS reject carried_forward without carried_from_day")

        for role in ("sjv_readonly", "sjv_api"):
            with conn.transaction():
                conn.execute(f"SET LOCAL ROLE {role}")
                count = conn.execute("SELECT count(*) FROM meter_daily_values").fetchone()[0]
                if count < 2:
                    fail(f"{role} SELECT saw {count} rows")
        print("PASS SELECT sjv_readonly and sjv_api")

        dml = (
            "INSERT INTO meter_daily_values ("
            "meter_id, day, value, value_origin, quality, source_reading_id, "
            "computed_at, computation_reason"
            f") VALUES ({ids['meter_a']}, '2026-12-20', 1, 'observed', 'valid', "
            f"{ids['valid_a']}, now(), 'daily_close')"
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
                "UPDATE meter_daily_values SET row_version = row_version + 1",
                "42501",
            )
            expect_sqlstate(conn, role, "DELETE FROM meter_daily_values", "42501")
        print("PASS DML denied for application roles")

        print("PASS meter_daily_values M1 suite")


if __name__ == "__main__":
    main()
