"""DB checks for target-model migrations 0019–0029."""

import os

import psycopg

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
HEAD = "0030_ingest_raw_queue"


def fail(message):
    raise SystemExit(message)


def expect_denied(conn, role, statement, sqlstates=("42501", "28000")):
    try:
        with conn.transaction():
            conn.execute(f"SET LOCAL ROLE {role}")
            conn.execute(statement)
    except psycopg.Error as exc:
        if exc.sqlstate not in sqlstates:
            fail(f"{role}: expected {sqlstates}, got {exc.sqlstate}: {exc}")
        return
    fail(f"{role} was allowed: {statement}")


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"alembic version is {version}")
        print("PASS alembic head")

        # --- 0019 grants / secrets ---
        expect_denied(
            conn,
            "sjv_collector",
            "INSERT INTO unknown_meter_sightings (meter_key, first_seen_at, last_seen_at, sighting_count) "
            "VALUES (decode('00', 'hex'), now(), now(), 1)",
        )
        print("PASS collector cannot insert unknown_meter_sightings")

        expect_denied(
            conn,
            "sjv_readonly",
            "SELECT aes_key_enc FROM meters LIMIT 1",
        )
        expect_denied(
            conn,
            "sjv_readonly",
            "SELECT password_hash FROM users LIMIT 1",
        )
        print("PASS readonly secrets revoked")

        row = conn.execute(
            "SELECT has_table_privilege('sjv_collector', 'meter_installations', 'SELECT')"
        ).fetchone()
        if row != (True,):
            fail("collector missing SELECT on meter_installations")
        print("PASS collector SELECT meter_installations")

        # --- 0020 keeper ---
        cols = {
            r[0]
            for r in conn.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'raw_telegram_daily'"
            )
        }
        for name in ("original_frame", "frame_format", "crc_included"):
            if name not in cols:
                fail(f"raw_telegram_daily missing {name}")
        print("PASS keeper D1 columns")

        # --- 0024 RBAC ---
        roles = dict(
            conn.execute("SELECT code, is_assignable FROM roles").fetchall()
        )
        if roles.get("admin") is not True or roles.get("member") is not True:
            fail(f"assignable roles wrong: {roles}")
        if roles.get("board") is not False or roles.get("technician") is not False:
            fail(f"non-assignable roles wrong: {roles}")
        perms = conn.execute("SELECT count(*) FROM permissions").fetchone()[0]
        if perms != 0:
            fail(f"permissions seed must be empty, got {perms}")
        print("PASS roles seed / empty permissions")

        # --- 0022 telemetry ---
        exists = conn.execute(
            "SELECT 1 FROM pg_class WHERE relname = 'device_telemetry' AND relkind = 'p'"
        ).fetchone()
        if exists is None:
            fail("device_telemetry missing")
        print("PASS device_telemetry")

        # --- 0026/0027/0028 ---
        for table in (
            "zones",
            "meter_diagnostic_state",
            "meter_diagnostic_history",
            "meter_coverage_expectations",
            "alert_rules",
            "alert_instances",
            "notifications",
            "meter_source_assignments",
        ):
            if (
                conn.execute(
                    "SELECT 1 FROM pg_class WHERE relname = %s AND relkind = 'r'",
                    (table,),
                ).fetchone()
                is None
            ):
                fail(f"missing {table}")
        print("PASS R41/registry tables")

        # technician not assignable via trigger
        user_id = conn.execute(
            """
            INSERT INTO users (email, display_name, status)
            VALUES ('target-model@example.test', 'TM', 'active')
            RETURNING id
            """
        ).fetchone()[0]
        try:
            with conn.transaction():
                conn.execute(
                    "INSERT INTO user_roles (user_id, role_code) VALUES (%s, 'technician')",
                    (user_id,),
                )
            fail("technician assign should fail")
        except psycopg.Error:
            print("PASS technician not assignable")

        conn.execute(
            "INSERT INTO user_roles (user_id, role_code) VALUES (%s, 'admin')",
            (user_id,),
        )
        print("PASS admin assignable")

        # notifications require alert_instance_id
        expect_denied(
            conn,
            "sjv_owner",
            "INSERT INTO notifications (kind, recipient, subject, body) "
            "VALUES ('alert_opened', 'a@b.c', 's', 'b')",
            sqlstates=("23502", "23503", "42501"),
        )
        # owner bypasses NOT NULL? actually NOT NULL still applies. 23502.
        print("PASS notifications require alert_instance")

        # retention helpers exist
        for fn in (
            "sjv_retain_raw_telegram_daily",
            "sjv_retain_device_events_month",
            "sjv_retention_raw_keeper_ready",
            "sjv_raw_telegram_daily_upsert",
            "sjv_ensure_raw_telegram_partition",
            "sjv_retain_notifications",
            "sjv_retain_resolved_alert_instances",
            "sjv_retain_meter_diagnostic_history",
        ):
            if (
                conn.execute(
                    "SELECT 1 FROM pg_proc WHERE proname = %s",
                    (fn,),
                ).fetchone()
                is None
            ):
                fail(f"missing function {fn}")
        print("PASS retention/keeper functions")

        print("TARGET_MODEL_TESTS_OK")


if __name__ == "__main__":
    main()
