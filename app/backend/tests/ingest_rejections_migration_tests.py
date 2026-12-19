"""Isolated checks for migration 0031_ingest_rejections_mqtt_delivery.

The suite runs after alembic upgrade head, so the unique index already exists.
Scenarios that need the pre-migration catalog drop the index inside a
transaction and roll back. Existing production-like rows are not committed.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.errors import UniqueViolation
from psycopg.types.json import Json

from sjv_db.sql_script import sql_statements

URL = os.environ["SJV_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)
HERE = Path(__file__).resolve().parent
MIGRATION_SQL = HERE.parent.joinpath("alembic", "versions", "0031_post.sql")
HEAD = "0031_ingest_rejections_mqtt_delivery"
TARGET_INDEX = "uq_ingest_rejections_mqtt_delivery_sha256"
VALID_HASH = "a" * 64
OTHER_HASH = "b" * 64


def fail(message):
    raise SystemExit(message)


def month_start(moment=None):
    current = moment or datetime.now(timezone.utc)
    return date(current.year, current.month, 1)


def add_months(month, delta):
    year = month.year + (month.month - 1 + delta) // 12
    mon = (month.month - 1 + delta) % 12 + 1
    return date(year, mon, 1)


def child_name(month):
    return f"ingest_rejections_p{month:%Y%m}"


def month_timestamp(month):
    return datetime(month.year, month.month, 15, 12, 0, tzinfo=timezone.utc)


def load_migration_statements():
    script = MIGRATION_SQL.read_text(encoding="utf-8")
    statements = sql_statements(script)
    if not statements:
        fail("0031_post.sql is empty")
    return statements


def run_migration_sql(conn, statements):
    conn.execute("SET ROLE sjv_owner")
    for statement in statements:
        conn.execute(statement)


def drop_target_index(conn):
    conn.execute(f"DROP INDEX IF EXISTS public.{TARGET_INDEX}")


def ensure_month(conn, month):
    conn.execute(
        "SELECT sjv_create_month_partition('public.ingest_rejections'::regclass, %s)",
        (month,),
    )


def insert_rejection(conn, *, transport, detail, month=None, reason="unparseable"):
    month = month or month_start()
    conn.execute(
        """
        INSERT INTO ingest_rejections (
            partition_month, received_at, transport, reason, detail
        ) VALUES (%s, %s, %s, %s, %s)
        """,
        (
            month,
            month_timestamp(month),
            transport,
            reason,
            None if detail is None else Json(detail),
        ),
    )


def row_count(conn):
    return conn.execute("SELECT count(*) FROM ingest_rejections").fetchone()[0]


def parent_index_row(conn):
    return conn.execute(
        """
        SELECT
            idx.relkind,
            i.indisunique,
            i.indisvalid,
            i.indisready,
            i.indislive,
            pg_get_indexdef(i.indexrelid)
        FROM pg_class AS idx
        JOIN pg_index AS i ON i.indexrelid = idx.oid
        JOIN pg_namespace AS nsp ON nsp.oid = idx.relnamespace
        WHERE nsp.nspname = 'public'
          AND idx.relname = %s
        """,
        (TARGET_INDEX,),
    ).fetchone()


def assert_parent_index(conn):
    row = parent_index_row(conn)
    if row is None:
        fail("parent index is missing")
    relkind, unique, valid, ready, live, definition = row
    if relkind != "I" or not unique or not valid or not ready or not live:
        fail(f"parent index flags are wrong: {row}")
    if "partition_month" not in definition or "delivery_sha256" not in definition:
        fail(f"parent index definition is unexpected: {definition}")
    if "mqtt" not in definition:
        fail(f"parent index predicate is unexpected: {definition}")


def assert_child_links(conn):
    missing = conn.execute(
        """
        SELECT child_tbl.relname
        FROM pg_inherits AS table_inheritance
        JOIN pg_class AS child_tbl ON child_tbl.oid = table_inheritance.inhrelid
        LEFT JOIN LATERAL (
            SELECT ci.indexrelid, ci.indisunique, ci.indisvalid, ci.indisready, ci.indislive
            FROM pg_index AS ci
            JOIN pg_inherits AS index_inheritance
              ON index_inheritance.inhrelid = ci.indexrelid
            WHERE ci.indrelid = child_tbl.oid
              AND index_inheritance.inhparent = %s::regclass
        ) AS child_meta ON true
        WHERE table_inheritance.inhparent = 'public.ingest_rejections'::regclass
          AND (
                child_meta.indexrelid IS NULL
                OR child_meta.indisunique IS DISTINCT FROM true
                OR NOT child_meta.indisvalid
                OR NOT child_meta.indisready
                OR NOT child_meta.indislive
          )
        ORDER BY child_tbl.relname
        """,
        (f"public.{TARGET_INDEX}",),
    ).fetchall()
    if missing:
        fail("child index links are missing or invalid: " + ", ".join(row[0] for row in missing))
    child_count = conn.execute(
        """
        SELECT count(*)
        FROM pg_inherits
        WHERE inhparent = 'public.ingest_rejections'::regclass
        """
    ).fetchone()[0]
    attached = conn.execute(
        """
        SELECT count(*)
        FROM pg_inherits
        WHERE inhparent = %s::regclass
        """,
        (f"public.{TARGET_INDEX}",),
    ).fetchone()[0]
    if attached != child_count:
        fail(f"attached child indexes {attached} != partitions {child_count}")


def with_rollback(conn, body):
    conn.execute("BEGIN")
    try:
        body()
    finally:
        conn.execute("ROLLBACK")


def expect_migration_failure(conn, statements, setup, label):
    def body():
        setup()
        try:
            run_migration_sql(conn, statements)
        except psycopg.Error:
            return
        fail(f"{label}: migration succeeded")

    with_rollback(conn, body)
    print(f"PASS {label}")


def scenario_head(conn):
    version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    if version != (HEAD,):
        fail(f"alembic version is {version}")
    print("PASS alembic head 0031_ingest_rejections_mqtt_delivery")


def scenario_index_created(conn):
    assert_parent_index(conn)
    assert_child_links(conn)
    print("PASS unique index exists after upgrade")


def scenario_validity(conn):
    row = parent_index_row(conn)
    if row is None or not row[2] or not row[3]:
        fail(f"parent index is not valid and ready: {row}")
    invalid = conn.execute(
        """
        SELECT idx.relname
        FROM pg_class AS tbl
        JOIN pg_index AS i ON i.indrelid = tbl.oid
        JOIN pg_class AS idx ON idx.oid = i.indexrelid
        WHERE (
                tbl.oid = 'public.ingest_rejections'::regclass
                OR tbl.oid IN (
                    SELECT inhrelid
                    FROM pg_inherits
                    WHERE inhparent = 'public.ingest_rejections'::regclass
                )
              )
          AND idx.relname LIKE '%mqtt_delivery_sha256%'
          AND (NOT i.indisvalid OR NOT i.indisready OR NOT i.indislive)
        """
    ).fetchall()
    if invalid:
        fail("index is not valid/ready: " + ", ".join(row[0] for row in invalid))
    print("PASS index indisvalid and indisready")


def scenario_uniqueness(conn):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        insert_rejection(conn, transport="mqtt", detail={"delivery_sha256": VALID_HASH})
        try:
            insert_rejection(conn, transport="mqtt", detail={"delivery_sha256": VALID_HASH})
        except UniqueViolation:
            return
        fail("duplicate MQTT hash in one month was accepted")

    with_rollback(conn, body)
    print("PASS unique index rejects a duplicate hash")


def scenario_rerun_existing_correct(conn, statements):
    def body():
        run_migration_sql(conn, statements)
        assert_parent_index(conn)
        assert_child_links(conn)

    with_rollback(conn, body)
    print("PASS existing correct index")


def scenario_create_from_absent(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        drop_target_index(conn)
        if parent_index_row(conn) is not None:
            fail("target index was not dropped")
        run_migration_sql(conn, statements)
        assert_parent_index(conn)
        assert_child_links(conn)

    with_rollback(conn, body)
    print("PASS successful index creation")


def scenario_invalid_hash(conn, statements):
    def setup():
        conn.execute("DELETE FROM ingest_rejections")
        drop_target_index(conn)
        insert_rejection(conn, transport="mqtt", detail={"delivery_sha256": "NOT-A-HASH"})

    expect_migration_failure(conn, statements, setup, "invalid hash rejected")


def scenario_duplicate_same_month(conn, statements):
    def setup():
        conn.execute("DELETE FROM ingest_rejections")
        drop_target_index(conn)
        insert_rejection(conn, transport="mqtt", detail={"delivery_sha256": VALID_HASH})
        insert_rejection(conn, transport="mqtt", detail={"delivery_sha256": VALID_HASH})

    expect_migration_failure(conn, statements, setup, "duplicate hash in one month rejected")


def scenario_same_hash_other_month(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        drop_target_index(conn)
        previous = add_months(month_start(), -1)
        ensure_month(conn, previous)
        insert_rejection(conn, transport="mqtt", detail={"delivery_sha256": VALID_HASH})
        insert_rejection(
            conn,
            transport="mqtt",
            detail={"delivery_sha256": VALID_HASH},
            month=previous,
        )
        run_migration_sql(conn, statements)
        assert_parent_index(conn)
        if row_count(conn) != 2:
            fail("same hash in different months was not preserved")

    with_rollback(conn, body)
    print("PASS same hash in different months")


def scenario_historical_without_hash(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        drop_target_index(conn)
        insert_rejection(conn, transport="https", detail={"size_bytes": 12})
        insert_rejection(conn, transport=None, detail=None)
        run_migration_sql(conn, statements)
        assert_parent_index(conn)
        if row_count(conn) != 2:
            fail("historical rows without hash were not preserved")

    with_rollback(conn, body)
    print("PASS historical rows without hash")


def scenario_mqtt_without_hash(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        drop_target_index(conn)
        insert_rejection(conn, transport="mqtt", detail={"size_bytes": 12})
        run_migration_sql(conn, statements)
        assert_parent_index(conn)
        leftover = conn.execute(
            """
            SELECT count(*)
            FROM ingest_rejections
            WHERE transport = 'mqtt'
              AND (detail IS NULL OR NOT (detail ? 'delivery_sha256'))
            """
        ).fetchone()[0]
        if leftover != 1:
            fail("MQTT row without hash was not preserved")

    with_rollback(conn, body)
    print("PASS MQTT row without hash is preserved as historical")


def scenario_wrong_index_definition(conn, statements):
    def setup():
        conn.execute("DELETE FROM ingest_rejections")
        drop_target_index(conn)
        conn.execute(
            f"CREATE INDEX {TARGET_INDEX} ON ingest_rejections (received_at)"
        )

    expect_migration_failure(conn, statements, setup, "wrong existing index definition rejected")


def scenario_missing_child_index(conn, statements):
    def setup():
        conn.execute("DELETE FROM ingest_rejections")
        drop_target_index(conn)
        omitted = child_name(month_start())
        conn.execute(
            """
            CREATE UNIQUE INDEX uq_ingest_rejections_mqtt_delivery_sha256
            ON ONLY public.ingest_rejections (
                partition_month,
                (detail->>'delivery_sha256')
            )
            WHERE transport = 'mqtt'
              AND detail ? 'delivery_sha256'
            """
        )
        children = conn.execute(
            """
            SELECT child.relname
            FROM pg_inherits AS inheritance
            JOIN pg_class AS child ON child.oid = inheritance.inhrelid
            WHERE inheritance.inhparent = 'public.ingest_rejections'::regclass
            ORDER BY child.relname
            """
        ).fetchall()
        attached = 0
        for (partition_name,) in children:
            if partition_name == omitted:
                continue
            child_index = f"{partition_name}_mqtt_sha256"
            conn.execute(
                sql.SQL(
                    """
                    CREATE UNIQUE INDEX {}
                    ON {} (
                        partition_month,
                        (detail->>'delivery_sha256')
                    )
                    WHERE transport = 'mqtt'
                      AND detail ? 'delivery_sha256'
                    """
                ).format(
                    sql.Identifier(child_index),
                    sql.Identifier(partition_name),
                )
            )
            conn.execute(
                sql.SQL("ALTER INDEX {} ATTACH PARTITION {}").format(
                    sql.Identifier(TARGET_INDEX),
                    sql.Identifier(child_index),
                )
            )
            attached += 1
        if attached == 0:
            fail("no child indexes were attached")

    expect_migration_failure(conn, statements, setup, "missing child index rejected")


def scenario_invalid_child_index(conn, statements):
    def setup():
        conn.execute("DELETE FROM ingest_rejections")
        child = conn.execute(
            """
            SELECT child_idx.relname
            FROM pg_inherits AS table_inheritance
            JOIN pg_class AS child_tbl ON child_tbl.oid = table_inheritance.inhrelid
            JOIN pg_index AS child_meta ON child_meta.indrelid = child_tbl.oid
            JOIN pg_class AS child_idx ON child_idx.oid = child_meta.indexrelid
            JOIN pg_inherits AS index_inheritance
              ON index_inheritance.inhrelid = child_idx.oid
            WHERE table_inheritance.inhparent = 'public.ingest_rejections'::regclass
              AND child_tbl.relname = %s
              AND index_inheritance.inhparent = %s::regclass
            """,
            (child_name(month_start()), f"public.{TARGET_INDEX}"),
        ).fetchone()
        if child is None:
            fail("current child unique index is missing")
        conn.execute("SET LOCAL allow_system_table_mods = on")
        conn.execute(
            """
            UPDATE pg_index
            SET indisvalid = false
            WHERE indexrelid = %s::regclass
            """,
            (f"public.{child[0]}",),
        )

    expect_migration_failure(conn, statements, setup, "invalid child index rejected")


def scenario_new_partition_inherits_index(conn):
    def body():
        future = add_months(month_start(), 4)
        ensure_month(conn, future)
        child = child_name(future)
        attached = conn.execute(
            """
            SELECT child_idx.relname, child_meta.indisvalid, child_meta.indisready
            FROM pg_class AS child_tbl
            JOIN pg_index AS child_meta ON child_meta.indrelid = child_tbl.oid
            JOIN pg_class AS child_idx ON child_idx.oid = child_meta.indexrelid
            JOIN pg_inherits AS index_inheritance
              ON index_inheritance.inhrelid = child_idx.oid
            WHERE child_tbl.relname = %s
              AND index_inheritance.inhparent = %s::regclass
            """,
            (child, f"public.{TARGET_INDEX}"),
        ).fetchone()
        if attached is None:
            fail(f"new partition {child} did not inherit the unique index")
        if not attached[1] or not attached[2]:
            fail(f"inherited child index is not valid/ready: {attached}")
        assert_child_links(conn)

    with_rollback(conn, body)
    print("PASS new partition inherits the unique index")


def main():
    statements = load_migration_statements()
    with psycopg.connect(URL, autocommit=True) as conn:
        scenario_head(conn)
        scenario_index_created(conn)
        scenario_validity(conn)
        scenario_uniqueness(conn)
        scenario_rerun_existing_correct(conn, statements)
        scenario_create_from_absent(conn, statements)
        scenario_invalid_hash(conn, statements)
        scenario_duplicate_same_month(conn, statements)
        scenario_same_hash_other_month(conn, statements)
        scenario_historical_without_hash(conn, statements)
        scenario_mqtt_without_hash(conn, statements)
        scenario_wrong_index_definition(conn, statements)
        scenario_missing_child_index(conn, statements)
        scenario_invalid_child_index(conn, statements)
        scenario_new_partition_inherits_index(conn)
        leftover = conn.execute(
            "SELECT to_regclass('public.uq_ingest_rejections_mqtt_delivery_sha256')"
        ).fetchone()[0]
        if leftover is None:
            fail("target index was not restored after rollback")
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"alembic version after tests is {version}")
    print("INGEST_REJECTIONS_MIGRATION_TESTS_OK")


if __name__ == "__main__":
    try:
        main()
    except psycopg.Error as exc:
        fail(str(exc))
