"""Seed rows at alembic 0006 with pre-0007 physical column types.

Runs only inside the isolated harness after ``alembic upgrade 0006_esp_o4b``.
Forces integer/bigint types (as on a 0006-era DB) so 0007 ALTER TYPE is real,
then inserts known values including NULL for later verify.

Re-running is idempotent: if the fixture device already exists with the expected
shape, the script verifies and exits without inserting duplicates.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import psycopg

from isolated_database_url import isolated_schema_url

URL = isolated_schema_url(("sjv", "sjv_repeat"))

INT32_MAX = 2147483647
INT64_MAX = 9223372036854775807
RECEIVED = datetime(2026, 11, 15, 10, 0, tzinfo=timezone.utc)
PARTITION_MONTH = date(RECEIVED.year, RECEIVED.month, 1)
DEVICE_CODE = "t-uint-upgrade-seed"
MARKER = b"sjv-0007-upgrade-seed-v1"

PRE_0007_TYPES = {
    ("ingest_payload_items", "age_ms"): "int8",
    ("ingest_payload_items", "tx_boot"): "int4",
    ("ingest_payload_items", "tx_uptime_ms"): "int8",
    ("ingest_receipts", "age_ms"): "int8",
    ("ingest_receipts", "tx_uptime_ms"): "int8",
}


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


def ensure_partitions(conn, month: date):
    """Create month partitions via SECURITY DEFINER helper (idempotent).

    Login ``sjv_bootstrap`` can execute after ``RESET ROLE``; the function is
    granted to ``sjv_maintenance`` and owned such that bootstrap may call it.
    ``CREATE TABLE IF NOT EXISTS`` keeps re-runs safe.
    """

    for parent in ("ingest_payloads", "ingest_payload_items", "ingest_receipts"):
        bootstrap_sql(
            conn,
            "SELECT sjv_create_month_partition(%s::regclass, %s)",
            (parent, month),
        )


def force_pre_0007_types(conn):
    """Match 0006-era physical types so upgrade 0007 must ALTER them."""

    for conname in (
        "ck_ingest_payload_items_age_ms",
        "ck_ingest_payload_items_tx_boot",
        "ck_ingest_payload_items_tx_uptime_ms",
        "ck_ingest_receipts_age_ms",
        "ck_ingest_receipts_tx_uptime_ms",
    ):
        table = (
            "ingest_payload_items"
            if "payload_items" in conname
            else "ingest_receipts"
        )
        bootstrap_sql(
            conn,
            f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {conname}",
        )

    bootstrap_sql(
        conn,
        """
        ALTER TABLE ingest_payload_items
            ALTER COLUMN age_ms TYPE bigint
            USING age_ms::bigint
        """,
    )
    bootstrap_sql(
        conn,
        """
        ALTER TABLE ingest_payload_items
            ALTER COLUMN tx_boot TYPE integer
            USING tx_boot::integer
        """,
    )
    bootstrap_sql(
        conn,
        """
        ALTER TABLE ingest_payload_items
            ALTER COLUMN tx_uptime_ms TYPE bigint
            USING tx_uptime_ms::bigint
        """,
    )
    bootstrap_sql(
        conn,
        """
        ALTER TABLE ingest_receipts
            ALTER COLUMN age_ms TYPE bigint
            USING age_ms::bigint
        """,
    )
    bootstrap_sql(
        conn,
        """
        ALTER TABLE ingest_receipts
            ALTER COLUMN tx_uptime_ms TYPE bigint
            USING tx_uptime_ms::bigint
        """,
    )


def assert_pre_types(conn):
    """Require exactly the five parent columns with pre-0007 physical types."""

    rows = conn.execute(
        """
        SELECT c.relname, a.attname, t.typname
        FROM pg_attribute AS a
        JOIN pg_class AS c ON c.oid = a.attrelid
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_type AS t ON t.oid = a.atttypid
        WHERE n.nspname = 'public'
          AND c.relname IN ('ingest_payload_items', 'ingest_receipts')
          AND c.relkind IN ('p', 'r')
          AND a.attname IN ('age_ms', 'tx_boot', 'tx_uptime_ms')
          AND a.attnum > 0
          AND NOT a.attisdropped
        ORDER BY c.relname, a.attname
        """
    ).fetchall()
    if len(rows) != len(PRE_0007_TYPES):
        fail(
            f"expected exactly {len(PRE_0007_TYPES)} parent columns, "
            f"got {len(rows)}: {rows!r}"
        )
    got = {}
    for rel, att, typ in rows:
        key = (rel, att)
        if key not in PRE_0007_TYPES:
            fail(f"unexpected parent column {rel}.{att} typname={typ}")
        if key in got:
            fail(f"duplicate parent column row for {rel}.{att}")
        got[key] = typ
    missing = set(PRE_0007_TYPES) - set(got)
    if missing:
        fail(f"missing parent columns: {sorted(missing)!r}")
    for key, want_typ in PRE_0007_TYPES.items():
        if got[key] != want_typ:
            fail(
                f"pre-0007 type {key[0]}.{key[1]} is {got[key]!r}, "
                f"want {want_typ!r}"
            )
    print("PASS forced pre-0007 column types")


def assert_seed_shape(conn, device_id):
    """Exactly two payloads: A=1 item+1 receipt, B=2 items+1 receipt."""

    payloads = conn.execute(
        """
        SELECT id, partition_month, payload
        FROM ingest_payloads
        WHERE device_id = %s
        ORDER BY payload
        """,
        (device_id,),
    ).fetchall()
    if len(payloads) != 2:
        fail(f"expected exactly 2 seeded payloads, got {len(payloads)}")
    by_marker = {bytes(row[2]): (row[0], row[1]) for row in payloads}
    if MARKER + b"-a" not in by_marker or MARKER + b"-b" not in by_marker:
        fail(f"seed payload markers missing: {sorted(by_marker)!r}")

    p_a, m_a = by_marker[MARKER + b"-a"]
    p_b, m_b = by_marker[MARKER + b"-b"]

    items_a = conn.execute(
        """
        SELECT item_index FROM ingest_payload_items
        WHERE payload_id = %s AND partition_month = %s
        ORDER BY item_index
        """,
        (p_a, m_a),
    ).fetchall()
    if [row[0] for row in items_a] != [0]:
        fail(f"payload A expected one item index 0, got {items_a!r}")
    receipts_a = conn.execute(
        """
        SELECT item_index FROM ingest_receipts
        WHERE payload_id = %s AND partition_month = %s
        ORDER BY item_index
        """,
        (p_a, m_a),
    ).fetchall()
    if [row[0] for row in receipts_a] != [0]:
        fail(f"payload A expected one receipt index 0, got {receipts_a!r}")

    items_b = conn.execute(
        """
        SELECT item_index FROM ingest_payload_items
        WHERE payload_id = %s AND partition_month = %s
        ORDER BY item_index
        """,
        (p_b, m_b),
    ).fetchall()
    if [row[0] for row in items_b] != [0, 1]:
        fail(f"payload B expected item indexes 0,1 got {items_b!r}")
    receipts_b = conn.execute(
        """
        SELECT item_index FROM ingest_receipts
        WHERE payload_id = %s AND partition_month = %s
        ORDER BY item_index
        """,
        (p_b, m_b),
    ).fetchall()
    if [row[0] for row in receipts_b] != [1]:
        fail(f"payload B expected one receipt index 1, got {receipts_b!r}")

    return p_a, m_a, p_b, m_b


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != ("0006_esp_o4b",):
            fail(f"seed requires alembic 0006_esp_o4b, got {version}")

        existing = bootstrap_sql(
            conn,
            "SELECT id FROM devices WHERE code = %s",
            (DEVICE_CODE,),
        ).fetchone()
        if existing is not None:
            # Types may already be post-0007 if re-run after upgrade; only shape.
            p_a, m_a, p_b, _m_b = assert_seed_shape(conn, existing[0])
            print(
                f"PASS seed already present (idempotent) "
                f"payloads={p_a},{p_b} month={m_a} device={DEVICE_CODE}"
            )
            return

        force_pre_0007_types(conn)
        assert_pre_types(conn)

        # Alembic init creates only current UTC month + 3 forward; fixed RECEIVED
        # (2026-11) can fall outside that window when the harness runs later.
        ensure_partitions(conn, PARTITION_MONTH)

        conn.execute("SET ROLE sjv_collector")

        device_id = bootstrap_sql(
            conn,
            """
            INSERT INTO devices (code, kind, status)
            VALUES (%s, 'esp32', 'active')
            RETURNING id
            """,
            (DEVICE_CODE,),
        ).fetchone()[0]
        endpoint_id = bootstrap_sql(
            conn,
            """
            INSERT INTO ingest_endpoints (code, transport, status)
            VALUES (%s, 'mqtt', 'active')
            RETURNING id
            """,
            (f"ep-{DEVICE_CODE}",),
        ).fetchone()[0]
        source_id = bootstrap_sql(
            conn,
            """
            INSERT INTO ingest_sources (code, kind, device_id)
            VALUES (%s, 'device', %s)
            RETURNING id
            """,
            (DEVICE_CODE, device_id),
        ).fetchone()[0]

        # Row A: mid-range values
        p_a, m_a = conn.execute(
            """
            INSERT INTO ingest_payloads (
                ingest_source_id, endpoint_id, device_id, transport, received_at,
                content_kind, payload, origin, partition_month
            ) VALUES (
                %s, %s, %s, 'mqtt', %s,
                'opaque', %s, 'received',
                date_trunc('month', %s AT TIME ZONE 'UTC')::date
            )
            RETURNING id, partition_month
            """,
            (source_id, endpoint_id, device_id, RECEIVED, MARKER + b"-a", RECEIVED),
        ).fetchone()
        conn.execute(
            """
            INSERT INTO ingest_payload_items (
                partition_month, payload_id, payload_partition_month, item_index,
                original, message_kind, identifier_proven,
                age_ms, tx_boot, tx_uptime_ms
            ) VALUES (
                %s, %s, %s, 0, %s, 'raw_wmbus', false,
                %s, %s, %s
            )
            """,
            (m_a, p_a, m_a, MARKER + b"-a", 11401850, 17, 98402100),
        )
        conn.execute(
            """
            INSERT INTO ingest_receipts (
                partition_month, server_received_at, payload_id, payload_partition_month,
                content_hash, item_index, ingest_source_id, endpoint_id, device_id,
                transport, age_ms, tx_uptime_ms, status
            ) VALUES (
                %s, %s, %s, %s, sha256(%s), 0, %s, %s, %s,
                'mqtt', %s, %s, 'accepted'
            )
            """,
            (
                m_a,
                RECEIVED,
                p_a,
                m_a,
                MARKER + b"-a",
                source_id,
                endpoint_id,
                device_id,
                11401850,
                98402100,
            ),
        )

        # Row B: NULL time fields + max values that fit pre-0007 signed types
        p_b, m_b = conn.execute(
            """
            INSERT INTO ingest_payloads (
                ingest_source_id, endpoint_id, device_id, transport, received_at,
                content_kind, payload, origin, partition_month
            ) VALUES (
                %s, %s, %s, 'mqtt', %s,
                'opaque', %s, 'received',
                date_trunc('month', %s AT TIME ZONE 'UTC')::date
            )
            RETURNING id, partition_month
            """,
            (source_id, endpoint_id, device_id, RECEIVED, MARKER + b"-b", RECEIVED),
        ).fetchone()
        conn.execute(
            """
            INSERT INTO ingest_payload_items (
                partition_month, payload_id, payload_partition_month, item_index,
                original, message_kind, identifier_proven,
                age_ms, tx_boot, tx_uptime_ms
            ) VALUES (
                %s, %s, %s, 0, %s, 'raw_wmbus', false,
                NULL, NULL, NULL
            )
            """,
            (m_b, p_b, m_b, MARKER + b"-b-null"),
        )
        conn.execute(
            """
            INSERT INTO ingest_payload_items (
                partition_month, payload_id, payload_partition_month, item_index,
                original, message_kind, identifier_proven,
                age_ms, tx_boot, tx_uptime_ms
            ) VALUES (
                %s, %s, %s, 1, %s, 'raw_wmbus', false,
                %s, %s, %s
            )
            """,
            (m_b, p_b, m_b, MARKER + b"-b-max", INT64_MAX, INT32_MAX, INT64_MAX),
        )
        conn.execute(
            """
            INSERT INTO ingest_receipts (
                partition_month, server_received_at, payload_id, payload_partition_month,
                content_hash, item_index, ingest_source_id, endpoint_id, device_id,
                transport, age_ms, tx_uptime_ms, status
            ) VALUES (
                %s, %s, %s, %s, sha256(%s), 1, %s, %s, %s,
                'mqtt', NULL, NULL, 'accepted'
            )
            """,
            (
                m_b,
                RECEIVED,
                p_b,
                m_b,
                MARKER + b"-b-null-r",
                source_id,
                endpoint_id,
                device_id,
            ),
        )

        p_a2, m_a2, p_b2, _m_b2 = assert_seed_shape(conn, device_id)
        if (p_a2, m_a2, p_b2) != (p_a, m_a, p_b):
            fail("seed shape ids drifted after insert")
        print(
            f"PASS seeded upgrade fixtures "
            f"payloads={p_a},{p_b} month={m_a} device={DEVICE_CODE}"
        )


if __name__ == "__main__":
    main()
