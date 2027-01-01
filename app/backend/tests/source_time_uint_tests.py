"""PostgreSQL checks for 0007 age_ms / tx_boot / tx_uptime_ms uint ranges."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import psycopg

from isolated_database_url import isolated_schema_url

from check_constraint_util import SOURCE_TIME_UINT_CHECKS, uint_check_mismatch
from sjv_ingest.restore import load_envelope

URL = isolated_schema_url(("sjv_t_src_time", "sjv_t_src_time_r"))

UINT32_MAX = 4294967295
UINT64_MAX = 18446744073709551615
RECEIVED = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def fail(message):
    raise SystemExit(message)


def ensure_partitions(conn, month: date):
    """Create month partitions as the bootstrap/maintenance-capable role."""

    conn.execute("RESET ROLE")
    for parent in ("ingest_payloads", "ingest_payload_items", "ingest_receipts"):
        conn.execute(
            "SELECT sjv_create_month_partition(%s::regclass, %s)",
            (parent, month),
        )
    conn.execute("SET ROLE sjv_collector")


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


def expect_sqlstate(conn, sql, params, expected, label):
    """Expect a SQLSTATE inside a rolled-back transaction (no leftover rows)."""

    try:
        with conn.transaction():
            conn.execute(sql, params)
            raise RuntimeError(f"{label}: INSERT succeeded, expected {expected}")
    except psycopg.Error as exc:
        if exc.sqlstate != expected:
            fail(f"{label}: expected {expected}, got {exc.sqlstate}: {exc}")
        return
    except RuntimeError as exc:
        fail(str(exc))


def create_device_source(conn, code):
    device_id = bootstrap_sql(
        conn,
        """
        INSERT INTO devices (code, kind, status)
        VALUES (%s, 'esp32', 'active')
        RETURNING id
        """,
        (code,),
    ).fetchone()[0]
    endpoint_id = bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_endpoints (code, transport, status)
        VALUES (%s, 'mqtt', 'active')
        RETURNING id
        """,
        (f"ep-{code}",),
    ).fetchone()[0]
    source_id = bootstrap_sql(
        conn,
        """
        INSERT INTO ingest_sources (code, kind, device_id)
        VALUES (%s, 'device', %s)
        RETURNING id
        """,
        (code, device_id),
    ).fetchone()[0]
    return device_id, source_id, endpoint_id


def insert_payload(conn, source_id, endpoint_id, device_id, body):
    return conn.execute(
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
        (source_id, endpoint_id, device_id, RECEIVED, body, RECEIVED),
    ).fetchone()


def insert_item(
    conn,
    payload_id,
    month,
    body,
    *,
    age_ms,
    tx_boot,
    tx_uptime_ms,
    item_index=0,
):
    conn.execute(
        """
        INSERT INTO ingest_payload_items (
            partition_month, payload_id, payload_partition_month, item_index,
            original, message_kind, identifier_proven,
            age_ms, tx_boot, tx_uptime_ms
        ) VALUES (
            %s, %s, %s, %s,
            %s, 'raw_wmbus', false,
            %s, %s, %s
        )
        """,
        (
            month,
            payload_id,
            month,
            item_index,
            body,
            age_ms,
            tx_boot,
            tx_uptime_ms,
        ),
    )


def insert_receipt(conn, payload_id, month, source_id, endpoint_id, device_id, body, *, age_ms, tx_uptime_ms):
    return conn.execute(
        """
        INSERT INTO ingest_receipts (
            partition_month, server_received_at, payload_id, payload_partition_month,
            content_hash, item_index, ingest_source_id, endpoint_id, device_id,
            transport, age_ms, tx_uptime_ms, status
        ) VALUES (
            %s, %s, %s, %s,
            sha256(%s), 0, %s, %s, %s,
            'mqtt', %s, %s, 'accepted'
        )
        RETURNING id
        """,
        (
            month,
            RECEIVED,
            payload_id,
            month,
            body,
            source_id,
            endpoint_id,
            device_id,
            age_ms,
            tx_uptime_ms,
        ),
    ).fetchone()[0]


def column_udt(conn, table, column):
    return conn.execute(
        """
        SELECT t.typname
        FROM pg_attribute AS a
        JOIN pg_type AS t ON t.oid = a.atttypid
        WHERE a.attrelid = %s::regclass
          AND a.attname = %s
          AND NOT a.attisdropped
        """,
        (f"public.{table}", column),
    ).fetchone()[0]


def main():
    with psycopg.connect(URL, autocommit=True) as conn:
        conn.execute("SET ROLE sjv_collector")

        for table, conname, column, upper in SOURCE_TIME_UINT_CHECKS:
            row = conn.execute(
                """
                SELECT pg_get_constraintdef(c.oid)
                FROM pg_constraint AS c
                WHERE c.conrelid = %s::regclass
                  AND c.conname = %s
                  AND c.contype = 'c'
                """,
                (f"public.{table}", conname),
            ).fetchone()
            if row is None:
                fail(f"missing {table}.{conname}")
            mismatch = uint_check_mismatch(row[0], column, upper)
            if mismatch is not None:
                fail(mismatch)
        print("PASS 0007 CHECK definitions")

        for table, column, want in (
            ("ingest_payload_items", "age_ms", "numeric"),
            ("ingest_payload_items", "tx_boot", "int8"),
            ("ingest_payload_items", "tx_uptime_ms", "numeric"),
            ("ingest_receipts", "age_ms", "numeric"),
            ("ingest_receipts", "tx_uptime_ms", "numeric"),
        ):
            got = column_udt(conn, table, column)
            if got != want:
                fail(f"{table}.{column} typname={got!r} want {want!r}")
        print("PASS parent column types")

        parts = conn.execute(
            """
            SELECT c.relname
            FROM pg_inherits AS i
            JOIN pg_class AS c ON c.oid = i.inhrelid
            JOIN pg_class AS p ON p.oid = i.inhparent
            WHERE p.relname IN ('ingest_payload_items', 'ingest_receipts')
            ORDER BY c.relname
            """
        ).fetchall()
        if not parts:
            fail("expected month partitions for items/receipts")
        for (relname,) in parts:
            parent = (
                "ingest_payload_items"
                if relname.startswith("ingest_payload_items")
                else "ingest_receipts"
            )
            cols = [("age_ms", "numeric"), ("tx_uptime_ms", "numeric")]
            if parent == "ingest_payload_items":
                cols.append(("tx_boot", "int8"))
            for column, want in cols:
                got = column_udt(conn, relname, column)
                if got != want:
                    fail(f"partition {relname}.{column} typname={got!r} want {want!r}")
        print(f"PASS partition column types ({len(parts)} partitions)")

        device_id, source_id, endpoint_id = create_device_source(conn, "t-uint-max")
        ensure_partitions(conn, date(2026, 11, 1))
        body = b"uint-max-body"
        payload_id, month = insert_payload(conn, source_id, endpoint_id, device_id, body)
        insert_item(
            conn,
            payload_id,
            month,
            body,
            age_ms=UINT64_MAX,
            tx_boot=UINT32_MAX,
            tx_uptime_ms=UINT64_MAX,
        )
        raw = conn.execute(
            """
            SELECT age_ms, tx_boot, tx_uptime_ms
            FROM ingest_payload_items
            WHERE payload_id = %s AND partition_month = %s AND item_index = 0
            """,
            (payload_id, month),
        ).fetchone()
        if not isinstance(raw[0], Decimal) or int(raw[0]) != UINT64_MAX:
            fail(f"age_ms raw mismatch: {raw[0]!r}")
        if raw[1] != UINT32_MAX:
            fail(f"tx_boot raw mismatch: {raw[1]!r}")
        if not isinstance(raw[2], Decimal) or int(raw[2]) != UINT64_MAX:
            fail(f"tx_uptime_ms raw mismatch: {raw[2]!r}")
        item = load_envelope(conn, payload_id, month).items[0]
        if item.source_time.age_ms != UINT64_MAX:
            fail(f"restore age_ms={item.source_time.age_ms!r}")
        if item.source_time.tx_boot != UINT32_MAX:
            fail(f"restore tx_boot={item.source_time.tx_boot!r}")
        if item.source_time.tx_uptime_ms != UINT64_MAX:
            fail(f"restore tx_uptime_ms={item.source_time.tx_uptime_ms!r}")
        print("PASS max uint INSERT + restore")

        null_body = b"uint-null-body"
        null_payload, null_month = insert_payload(
            conn, source_id, endpoint_id, device_id, null_body
        )
        insert_item(
            conn,
            null_payload,
            null_month,
            null_body,
            age_ms=None,
            tx_boot=None,
            tx_uptime_ms=None,
        )
        null_item = load_envelope(conn, null_payload, null_month).items[0]
        if null_item.source_time is not None and (
            null_item.source_time.age_ms is not None
            or null_item.source_time.tx_boot is not None
            or null_item.source_time.tx_uptime_ms is not None
        ):
            # source_time may be None if all time fields null — also OK
            st = null_item.source_time
            if st.age_ms is not None or st.tx_boot is not None or st.tx_uptime_ms is not None:
                fail(f"NULL fields not preserved: {st!r}")
        print("PASS NULL age_ms/tx_boot/tx_uptime_ms")

        receipt_body = b"uint-receipt-max"
        r_payload, r_month = insert_payload(
            conn, source_id, endpoint_id, device_id, receipt_body
        )
        insert_item(
            conn,
            r_payload,
            r_month,
            receipt_body,
            age_ms=1,
            tx_boot=1,
            tx_uptime_ms=1,
        )
        insert_receipt(
            conn,
            r_payload,
            r_month,
            source_id,
            endpoint_id,
            device_id,
            receipt_body,
            age_ms=UINT64_MAX,
            tx_uptime_ms=UINT64_MAX,
        )
        r_raw = conn.execute(
            """
            SELECT age_ms, tx_uptime_ms FROM ingest_receipts
            WHERE payload_id = %s AND partition_month = %s AND item_index = 0
            """,
            (r_payload, r_month),
        ).fetchone()
        if int(r_raw[0]) != UINT64_MAX or int(r_raw[1]) != UINT64_MAX:
            fail(f"receipt max mismatch: {r_raw!r}")
        print("PASS receipt UINT64_MAX age_ms/tx_uptime_ms")

        # CHECK rejects: each attempt uses a savepoint (expect_sqlstate).
        bad_payload, bad_month = insert_payload(
            conn, source_id, endpoint_id, device_id, b"uint-bad"
        )
        item_negatives = (
            ("age_ms overflow", "age_ms", UINT64_MAX + 1, 0),
            ("age_ms negative", "age_ms", -1, 1),
            ("tx_boot overflow", "tx_boot", UINT32_MAX + 1, 2),
            ("tx_boot negative", "tx_boot", -1, 3),
            ("tx_uptime_ms overflow", "tx_uptime_ms", UINT64_MAX + 1, 4),
            ("tx_uptime_ms negative", "tx_uptime_ms", -1, 5),
        )
        for label, column, value, item_index in item_negatives:
            expect_sqlstate(
                conn,
                f"""
                INSERT INTO ingest_payload_items (
                    partition_month, payload_id, payload_partition_month, item_index,
                    original, message_kind, identifier_proven, {column}
                ) VALUES (%s, %s, %s, %s, %s, 'raw_wmbus', false, %s)
                """,
                (
                    bad_month,
                    bad_payload,
                    bad_month,
                    item_index,
                    f"uint-bad-{column}-{item_index}".encode(),
                    value,
                ),
                "23514",
                label,
            )
        print("PASS ingest_payload_items CHECK rejects")

        receipt_negatives = (
            ("receipt age_ms negative", "age_ms", -1),
            ("receipt age_ms overflow", "age_ms", UINT64_MAX + 1),
            ("receipt tx_uptime_ms negative", "tx_uptime_ms", -1),
            ("receipt tx_uptime_ms overflow", "tx_uptime_ms", UINT64_MAX + 1),
        )
        # Matching payload items so receipt item_index points at a real row.
        for index, _case in enumerate(receipt_negatives):
            item_index = 100 + index
            insert_item(
                conn,
                bad_payload,
                bad_month,
                f"uint-bad-receipt-item-{item_index}".encode(),
                age_ms=1,
                tx_boot=1,
                tx_uptime_ms=1,
                item_index=item_index,
            )
        for index, (label, column, value) in enumerate(receipt_negatives):
            item_index = 100 + index
            expect_sqlstate(
                conn,
                f"""
                INSERT INTO ingest_receipts (
                    partition_month, server_received_at, payload_id, payload_partition_month,
                    content_hash, item_index, ingest_source_id, endpoint_id, device_id,
                    transport, {column}, status
                ) VALUES (
                    %s, %s, %s, %s, sha256(%s), %s, %s, %s, %s,
                    'mqtt', %s, 'accepted'
                )
                """,
                (
                    bad_month,
                    RECEIVED,
                    bad_payload,
                    bad_month,
                    f"uint-bad-receipt-{index}".encode(),
                    item_index,
                    source_id,
                    endpoint_id,
                    device_id,
                    value,
                ),
                "23514",
                label,
            )
        print("PASS ingest_receipts CHECK rejects")
        print("PASS source_time_uint_tests")


if __name__ == "__main__":
    main()
