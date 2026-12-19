"""Verify 0007 upgrade preserved seeded values and applied new types."""

from __future__ import annotations

import os
from decimal import Decimal

import psycopg

from sjv_ingest.restore import load_envelope

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)

INT32_MAX = 2147483647
INT64_MAX = 9223372036854775807
DEVICE_CODE = "t-uint-upgrade-seed"
MARKER = b"sjv-0007-upgrade-seed-v1"


def fail(message):
    raise SystemExit(message)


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
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != ("0031_ingest_rejections_mqtt_delivery",):
            fail(f"verify requires alembic 0031_ingest_rejections_mqtt_delivery (post-0007 head), got {version}")

        for table, column, want in (
            ("ingest_payload_items", "age_ms", "numeric"),
            ("ingest_payload_items", "tx_boot", "int8"),
            ("ingest_payload_items", "tx_uptime_ms", "numeric"),
            ("ingest_receipts", "age_ms", "numeric"),
            ("ingest_receipts", "tx_uptime_ms", "numeric"),
        ):
            got = column_udt(conn, table, column)
            if got != want:
                fail(f"after 0007 {table}.{column} is {got}, want {want}")

        parts = conn.execute(
            """
            SELECT c.relname
            FROM pg_inherits AS i
            JOIN pg_class AS c ON c.oid = i.inhrelid
            JOIN pg_class AS p ON p.oid = i.inhparent
            WHERE p.relname IN ('ingest_payload_items', 'ingest_receipts')
            """
        ).fetchall()
        if not parts:
            fail("no partitions found after 0007")
        for (relname,) in parts:
            parent = (
                "ingest_payload_items"
                if relname.startswith("ingest_payload_items")
                else "ingest_receipts"
            )
            expect = [("age_ms", "numeric"), ("tx_uptime_ms", "numeric")]
            if parent == "ingest_payload_items":
                expect.append(("tx_boot", "int8"))
            for column, want in expect:
                got = column_udt(conn, relname, column)
                if got != want:
                    fail(f"partition {relname}.{column} is {got}, want {want}")
        print(f"PASS post-0007 types on parent + {len(parts)} partitions")

        conn.execute("SET ROLE sjv_collector")

        rows = conn.execute(
            """
            SELECT p.id, p.partition_month, p.payload
            FROM ingest_payloads AS p
            JOIN devices AS d ON d.id = p.device_id
            WHERE d.code = %s
            ORDER BY p.payload
            """,
            (DEVICE_CODE,),
        ).fetchall()
        if len(rows) != 2:
            fail(f"expected 2 seeded payloads, got {len(rows)}")

        by_marker = {bytes(r[2]): (r[0], r[1]) for r in rows}
        p_a, m_a = by_marker[MARKER + b"-a"]
        p_b, m_b = by_marker[MARKER + b"-b"]

        item_a = load_envelope(conn, p_a, m_a).items[0]
        if (
            item_a.source_time.age_ms != 11401850
            or item_a.source_time.tx_boot != 17
            or item_a.source_time.tx_uptime_ms != 98402100
        ):
            fail(f"row A restore mismatch: {item_a.source_time!r}")

        raw_a = conn.execute(
            """
            SELECT age_ms, tx_boot, tx_uptime_ms
            FROM ingest_payload_items
            WHERE payload_id = %s AND partition_month = %s AND item_index = 0
            """,
            (p_a, m_a),
        ).fetchone()
        if not isinstance(raw_a[0], Decimal) or int(raw_a[0]) != 11401850:
            fail(f"row A age_ms raw {raw_a[0]!r}")
        if raw_a[1] != 17:
            fail(f"row A tx_boot raw {raw_a[1]!r}")
        if not isinstance(raw_a[2], Decimal) or int(raw_a[2]) != 98402100:
            fail(f"row A tx_uptime_ms raw {raw_a[2]!r}")

        r_a = conn.execute(
            """
            SELECT age_ms, tx_uptime_ms FROM ingest_receipts
            WHERE payload_id = %s AND partition_month = %s AND item_index = 0
            """,
            (p_a, m_a),
        ).fetchone()
        if int(r_a[0]) != 11401850 or int(r_a[1]) != 98402100:
            fail(f"receipt A mismatch {r_a!r}")

        env_b = load_envelope(conn, p_b, m_b)
        if len(env_b.items) != 2:
            fail(f"row B expected 2 items, got {len(env_b.items)}")
        null_item = env_b.items[0]
        if null_item.source_time is not None:
            st = null_item.source_time
            if (
                st.age_ms is not None
                or st.tx_boot is not None
                or st.tx_uptime_ms is not None
            ):
                fail(f"NULL item not preserved: {st!r}")
        max_item = env_b.items[1]
        if (
            max_item.source_time.age_ms != INT64_MAX
            or max_item.source_time.tx_boot != INT32_MAX
            or max_item.source_time.tx_uptime_ms != INT64_MAX
        ):
            fail(f"max-fit item mismatch: {max_item.source_time!r}")

        r_null = conn.execute(
            """
            SELECT age_ms, tx_uptime_ms FROM ingest_receipts
            WHERE payload_id = %s AND partition_month = %s AND item_index = 1
            """,
            (p_b, m_b),
        ).fetchone()
        if r_null[0] is not None or r_null[1] is not None:
            fail(f"NULL receipt fields not preserved: {r_null!r}")

        print("PASS upgrade preserved mid-range, max-fit, and NULL values")
        print("PASS source_time_uint_upgrade_verify")


if __name__ == "__main__":
    main()
