"""PostgreSQL integration tests for resolve_trusted_auth (T3-B).

Runs only inside the isolated-schema harness on empty disposable databases.
Does not target production. Device codes are unique per process. The shared
``esp-mqtt`` endpoint row is parked/restored in-place (never dropped) so
``uq_ingest_endpoints_code`` stays intact.
"""

from __future__ import annotations

import uuid

import psycopg

from isolated_database_url import isolated_schema_url

from sjv_ingest.auth_resolve import (
    AuthResolveError,
    InactiveDeviceError,
    UnknownDeviceError,
    resolve_trusted_auth,
)

URL = isolated_schema_url(("sjv_t_auth_resolve", "sjv_t_auth_resolve_r"))
RUN = uuid.uuid4().hex[:12]


def fail(message):
    raise SystemExit(message)


def bootstrap_sql(conn, sql, params=None):
    previous = conn.execute("SELECT current_user").fetchone()[0]
    conn.execute("RESET ROLE")
    try:
        if params is None:
            return conn.execute(sql)
        return conn.execute(sql, params)
    finally:
        if previous == "sjv_collector":
            conn.execute("SET ROLE sjv_collector")


def ensure_esp_mqtt(conn, *, status="active", transport="mqtt"):
    row = bootstrap_sql(
        conn,
        """
        SELECT id, transport, status
        FROM ingest_endpoints
        WHERE code = 'esp-mqtt'
        """,
    ).fetchone()
    if row is None:
        return bootstrap_sql(
            conn,
            """
            INSERT INTO ingest_endpoints (code, transport, status)
            VALUES ('esp-mqtt', %s, %s)
            RETURNING id
            """,
            (transport, status),
        ).fetchone()[0]
    endpoint_id, current_transport, current_status = row
    if current_transport != transport or current_status != status:
        bootstrap_sql(
            conn,
            """
            UPDATE ingest_endpoints
            SET transport = %s, status = %s
            WHERE id = %s
            """,
            (transport, status, endpoint_id),
        )
    return endpoint_id


def create_device(conn, code, *, status="active"):
    return bootstrap_sql(
        conn,
        """
        INSERT INTO devices (code, kind, status)
        VALUES (%s, 'esp32', %s)
        RETURNING id
        """,
        (code, status),
    ).fetchone()[0]


def create_source(conn, code, device_id):
    return bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_sources (code, kind, device_id)
        VALUES (%s, 'device', %s)
        RETURNING id
        """,
        (code, device_id),
    ).fetchone()[0]


def park_esp_mqtt(conn):
    """Temporarily rename esp-mqtt so the resolver sees it as missing."""

    parked = f"esp-mqtt-parked-{RUN}"
    row = bootstrap_sql(
        conn,
        """
        UPDATE ingest_endpoints
        SET code = %s
        WHERE code = 'esp-mqtt'
        RETURNING id
        """,
        (parked,),
    ).fetchone()
    if row is None:
        fail("expected esp-mqtt row to park")
    return parked, row[0]


def unpark_esp_mqtt(conn, parked_code):
    bootstrap_sql(
        conn,
        """
        UPDATE ingest_endpoints
        SET code = 'esp-mqtt', transport = 'mqtt', status = 'active'
        WHERE code = %s
        """,
        (parked_code,),
    )


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("SET ROLE sjv_collector")

        endpoint_id = ensure_esp_mqtt(conn)
        ok_code = f"t3b-auth-ok-{RUN}"
        device_id = create_device(conn, ok_code)
        source_id = create_source(conn, ok_code, device_id)

        auth = resolve_trusted_auth(conn, ok_code)
        if (
            auth.device_id != device_id
            or auth.ingest_source_id != source_id
            or auth.endpoint_id != endpoint_id
        ):
            fail(f"unexpected TrustedEspAuth: {auth!r}")
        print("PASS resolve happy path")

        try:
            resolve_trusted_auth(conn, f"t3b-auth-missing-{RUN}")
        except UnknownDeviceError:
            print("PASS missing device")
        else:
            fail("missing device must fail")

        disabled_code = f"t3b-auth-disabled-{RUN}"
        create_device(conn, disabled_code, status="disabled")
        try:
            resolve_trusted_auth(conn, disabled_code)
        except InactiveDeviceError as exc:
            if exc.status != "disabled":
                fail(f"disabled device status mismatch: {exc.status!r}")
            print("PASS disabled device")
        except UnknownDeviceError:
            fail("disabled device must not be UnknownDeviceError")
        else:
            fail("disabled device must fail")

        revoked_code = f"t3b-auth-revoked-{RUN}"
        create_device(conn, revoked_code, status="revoked")
        try:
            resolve_trusted_auth(conn, revoked_code)
        except InactiveDeviceError as exc:
            if exc.status != "revoked":
                fail(f"revoked device status mismatch: {exc.status!r}")
            print("PASS revoked device")
        except UnknownDeviceError:
            fail("revoked device must not be UnknownDeviceError")
        else:
            fail("revoked device must fail")

        orphan_code = f"t3b-auth-no-source-{RUN}"
        create_device(conn, orphan_code)
        try:
            resolve_trusted_auth(conn, orphan_code)
        except UnknownDeviceError:
            fail("missing ingest_source must stay a system AuthResolveError")
        except AuthResolveError:
            print("PASS missing ingest_source")
        else:
            fail("device without source must fail")

        # ingest_sources has no status column — only missing/ambiguous bindings apply.
        cols = bootstrap_sql(
            conn,
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = 'ingest_sources'
              AND column_name = 'status'
            """,
        ).fetchall()
        if cols:
            fail("unexpected ingest_sources.status column; resolver assumption broken")
        print("PASS ingest_sources has no status column")

        ensure_esp_mqtt(conn, status="disabled")
        try:
            resolve_trusted_auth(conn, ok_code)
        except UnknownDeviceError:
            fail("inactive endpoint must stay a system AuthResolveError")
        except AuthResolveError:
            print("PASS inactive esp-mqtt endpoint")
        else:
            fail("inactive esp-mqtt must fail")
        ensure_esp_mqtt(conn, status="active")

        parked, _ = park_esp_mqtt(conn)
        try:
            try:
                resolve_trusted_auth(conn, ok_code)
            except AuthResolveError:
                print("PASS missing esp-mqtt endpoint")
            else:
                fail("missing esp-mqtt must fail")
        finally:
            unpark_esp_mqtt(conn, parked)

        # Unique code prevents a second esp-mqtt row; assert schema still holds.
        try:
            bootstrap_sql(
                conn,
                """
                INSERT INTO ingest_endpoints (code, transport, status)
                VALUES ('esp-mqtt', 'mqtt', 'active')
                """,
            )
        except psycopg.Error as exc:
            if exc.sqlstate != "23505":
                fail(f"expected unique violation for duplicate esp-mqtt, got {exc}")
            print(
                "PASS schema blocks multiple esp-mqtt "
                "(unit mock covers resolver ambiguous path)"
            )
        else:
            fail("duplicate esp-mqtt insert must violate uq_ingest_endpoints_code")

        # Leave catalog row active for any later inspection of this disposable DB.
        ensure_esp_mqtt(conn, status="active")
        print("PASS auth_resolve_tests")


if __name__ == "__main__":
    main()
