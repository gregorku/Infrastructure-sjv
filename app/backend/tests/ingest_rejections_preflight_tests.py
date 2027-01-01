"""Isolated checks for the ingest_rejections preflight SQL.

The SQL file is SELECT-only and is not migration 0031. Schema and data changes
stay inside this isolated database and roll back after each scenario.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg

from isolated_database_url import isolated_schema_url
from psycopg import sql
from psycopg.types.json import Json

from sjv_db.sql_script import sql_statements

URL = isolated_schema_url(("sjv_t_preflight", "sjv_t_preflight_r"))
HERE = Path(__file__).resolve().parent
PREFLIGHT = HERE.joinpath("ingest_rejections_preflight.sql")
HEAD = "0043_decode_d5_allowlist"
ISOLATED_DATABASES = frozenset(
    {
        "sjv_t_schema",
        "sjv_t_preflight",
        "sjv_t_rej_mig",
        "sjv_t_accept",
        "sjv_t_retention",
        "sjv_t_recovery",
        "sjv_t_ack_loader",
        "sjv_t_o4b",
        "sjv_t_trusted_esp",
        "sjv_t_auth_resolve",
        "sjv_t_ack_sweep",
        "sjv_t_src_time",
        "sjv_t_md_values",
        "sjv_t_md_recompute",
        "sjv_t_raw_daily",
        "sjv_t_raw_queue",
        "sjv_t_md_close",
        "sjv_t_r31",
        "sjv_t_registry",
        "sjv_t_entrances",
        "sjv_t_ing_filter",
        "sjv_t_ing_conc",
        "sjv_t_ing_ack",
        "sjv_t_mqtt_rej",
        "sjv_t_target",
        "sjv_t_schema_r",
        "sjv_t_preflight_r",
        "sjv_t_rej_mig_r",
        "sjv_t_accept_r",
        "sjv_t_retention_r",
        "sjv_t_recovery_r",
        "sjv_t_ack_loader_r",
        "sjv_t_o4b_r",
        "sjv_t_trusted_esp_r",
        "sjv_t_auth_resolve_r",
        "sjv_t_ack_sweep_r",
        "sjv_t_src_time_r",
        "sjv_t_md_values_r",
        "sjv_t_md_recompute_r",
        "sjv_t_raw_daily_r",
        "sjv_t_raw_queue_r",
        "sjv_t_md_close_r",
        "sjv_t_r31_r",
        "sjv_t_registry_r",
        "sjv_t_entrances_r",
        "sjv_t_ing_filter_r",
        "sjv_t_ing_conc_r",
        "sjv_t_ing_ack_r",
        "sjv_t_mqtt_rej_r",
        "sjv_t_target_r",
    }
)
TARGET_INDEX = "uq_ingest_rejections_mqtt_delivery_sha256"
VALID_HASH = "a" * 64
OTHER_HASH = "b" * 64
SEVERITY_RANK = {"PASS": 0, "WARNING": 1, "BLOCKER": 2}
DATE_LITERAL = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|ALTER|DROP|CREATE|TRUNCATE|GRANT|REVOKE|"
    r"COPY|CALL|DO|INTO|VACUUM|LOCK|REFRESH)\b",
    re.IGNORECASE,
)
WRITABLE_CTE = re.compile(
    r"\bWITH\b[\s\S]*\b(INSERT|UPDATE|DELETE|MERGE)\b",
    re.IGNORECASE,
)
PARENT_RELATION = re.compile(
    r"\b(?:FROM|JOIN)\s+public\.ingest_rejections\b",
    re.IGNORECASE,
)
WRITABLE_CTE_SAMPLES = (
    "WITH inserted AS (INSERT INTO ingest_rejections (reason) VALUES ('unparseable') RETURNING id) SELECT * FROM inserted",
    "WITH updated AS (UPDATE ingest_rejections SET reason = 'unparseable' RETURNING id) SELECT * FROM updated",
    "WITH deleted AS (DELETE FROM ingest_rejections RETURNING id) SELECT * FROM deleted",
)

CREATE_APPROVED_INDEX = """
CREATE UNIQUE INDEX uq_ingest_rejections_mqtt_delivery_sha256
ON public.ingest_rejections (
    partition_month,
    (detail->>'delivery_sha256')
)
WHERE transport = 'mqtt'
  AND detail ? 'delivery_sha256'
"""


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


def canonical_date_literal(value):
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            fail(f"partition bound is not an ISO date: {value!r}")
    else:
        fail(f"partition bound has unsupported type: {type(value).__name__}")
    canonical = parsed.isoformat()
    if DATE_LITERAL.fullmatch(canonical) is None:
        fail(f"partition bound is not canonical YYYY-MM-DD: {canonical!r}")
    if date.fromisoformat(canonical) != parsed:
        fail(f"partition bound failed canonical round-trip: {canonical!r}")
    return canonical


def assert_readonly_statement(statement):
    first = statement.lstrip().split(None, 1)[0].upper()
    if first not in {"SELECT", "WITH"}:
        fail(f"preflight statement is not SELECT/WITH: {first}")
    if FORBIDDEN.search(statement):
        fail(f"preflight statement contains a forbidden keyword: {statement[:80]}")
    if first == "WITH" and WRITABLE_CTE.search(statement):
        fail(f"preflight statement contains a writable CTE: {statement[:80]}")


def statement_needs_parent(statement):
    return (
        PARENT_RELATION.search(statement) is not None
        or "99_preflight_summary" in statement
    )


def parent_table_exists(conn):
    row = conn.execute(
        "SELECT to_regclass('public.ingest_rejections') IS NOT NULL"
    ).fetchone()
    return bool(row[0])


def load_preflight():
    script = PREFLIGHT.read_text(encoding="utf-8")
    statements = sql_statements(script)
    if not statements:
        fail("preflight SQL is empty")
    for statement in statements:
        assert_readonly_statement(statement)
    return statements


def worst(severities):
    return max(severities, key=lambda item: SEVERITY_RANK[item])


class PreflightResult:
    def __init__(self, rows, error=None, skipped=None, parent_missing=False):
        self.rows = rows
        self.error = error
        self.skipped = skipped or []
        self.parent_missing = parent_missing

    def severities(self, check_id):
        return [severity for cid, severity, _detail in self.rows if cid == check_id]

    def severity(self, check_id):
        found = self.severities(check_id)
        if not found:
            fail(f"preflight check {check_id} returned no rows")
        return worst(found)

    def summary(self):
        return self.severity("99_preflight_summary")

    def any_blocker(self):
        return any(severity == "BLOCKER" for _cid, severity, _detail in self.rows)

    def any_warning(self):
        return any(severity == "WARNING" for _cid, severity, _detail in self.rows)


def run_preflight(conn, statements):
    rows = []
    skipped = []
    parent_missing = not parent_table_exists(conn)
    try:
        for statement in statements:
            if parent_missing and statement_needs_parent(statement):
                skipped.append(statement)
                continue
            result = conn.execute(statement)
            fetched = result.fetchall()
            for row in fetched:
                rows.append((row[0], row[1], row[2]))
    except psycopg.Error as exc:
        fail(f"preflight SQL failed: {exc}")
    return PreflightResult(rows, skipped=skipped, parent_missing=parent_missing)


def assert_summary_rules(result, expected):
    if result.error is not None:
        fail(f"preflight summary could not run: {result.error}")
    summary = result.summary()
    if result.any_blocker() and summary != "BLOCKER":
        fail(f"summary is {summary} while a partial check is BLOCKER")
    if not result.any_blocker() and result.any_warning() and summary != "WARNING":
        fail(f"summary is {summary} while only WARNING remains")
    if not result.any_blocker() and not result.any_warning() and summary != "PASS":
        fail(f"summary is {summary} with no BLOCKER or WARNING")
    if summary != expected:
        fail(f"summary is {summary}, expected {expected}")


def ensure_previous_month(conn):
    previous = add_months(month_start(), -1)
    conn.execute(
        "SELECT sjv_create_month_partition('public.ingest_rejections'::regclass, %s)",
        (previous,),
    )


def insert_rejection(conn, *, transport, detail, month=None):
    month = month or month_start()
    conn.execute(
        """
        INSERT INTO ingest_rejections (
            partition_month, received_at, transport, reason, detail
        ) VALUES (%s, %s, %s, 'unparseable', %s)
        """,
        (month, datetime.now(timezone.utc), transport, None if detail is None else Json(detail)),
    )


def current_child_index(conn):
    row = conn.execute(
        """
        SELECT child_idx.relname
        FROM pg_inherits AS table_inheritance
        JOIN pg_class AS child_tbl ON child_tbl.oid = table_inheritance.inhrelid
        JOIN pg_index AS child_meta ON child_meta.indrelid = child_tbl.oid
        JOIN pg_class AS child_idx ON child_idx.oid = child_meta.indexrelid
        JOIN pg_inherits AS index_inheritance
          ON index_inheritance.inhrelid = child_idx.oid
        JOIN pg_class AS parent_idx ON parent_idx.oid = index_inheritance.inhparent
        WHERE table_inheritance.inhparent = 'public.ingest_rejections'::regclass
          AND child_tbl.relname = %s
          AND parent_idx.relname = %s
        """,
        (child_name(month_start()), TARGET_INDEX),
    ).fetchone()
    if row is None:
        fail("current child unique index is missing")
    return row[0]


def drop_target_index(conn):
    if parent_table_exists(conn):
        conn.execute(f"DROP INDEX IF EXISTS public.{TARGET_INDEX}")


def with_rollback(conn, body):
    conn.execute("BEGIN")
    try:
        # Isolated upgrade head already applied 0031. Preflight scenarios still
        # model the pre-migration catalog, so the target index is dropped inside
        # the transaction and restored by ROLLBACK.
        drop_target_index(conn)
        body()
    finally:
        conn.execute("ROLLBACK")


def scenario_select_only(statements):
    if not any("99_preflight_summary" in statement for statement in statements):
        fail("preflight SQL is missing 99_preflight_summary")
    for sample in WRITABLE_CTE_SAMPLES:
        try:
            assert_readonly_statement(sample)
        except SystemExit:
            continue
        fail(f"read-only validator accepted writable CTE: {sample}")
    print("PASS preflight SQL is SELECT-only")


def scenario_isolation(conn):
    database = conn.execute("SELECT current_database()").fetchone()[0]
    if database not in ISOLATED_DATABASES:
        fail(f"unexpected database {database}")
    version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    if version != (HEAD,):
        fail(f"alembic version is {version}")
    print("PASS isolated database identity")


def scenario_happy_path(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        result = run_preflight(conn, statements)
        if result.severity("01_parent_table") != "PASS":
            fail(f"parent check is {result.severity('01_parent_table')}")
        if result.severity("02_partitions") != "PASS":
            fail(f"partition check is {result.severity('02_partitions')}")
        if result.severity("03_default_partition") != "PASS":
            fail("default partition check failed")
        if result.severity("04_target_index") != "PASS":
            fail(f"absent target index check is {result.severity('04_target_index')}")
        if result.severity("05_existing_delivery_sha256") != "PASS":
            fail("unexpected delivery_sha256 rows")
        if result.severity("09_parent_child_index_links") != "PASS":
            fail("parent/child index links failed")
        if result.severity("10_index_validity") != "PASS":
            fail("index validity failed")
        assert_summary_rules(result, "PASS")

    with_rollback(conn, body)
    print("PASS happy path summary")


def scenario_missing_parent(conn, statements):
    def body():
        conn.execute("DROP TABLE public.ingest_rejections CASCADE")
        result = run_preflight(conn, statements)
        if result.error is not None:
            fail(f"missing parent produced an unexpected SQL error: {result.error}")
        if not result.parent_missing:
            fail("runner did not observe the missing parent table")
        if result.severity("01_parent_table") != "BLOCKER":
            fail("missing parent did not return BLOCKER")
        ran_ids = {check_id for check_id, _severity, _detail in result.rows}
        forbidden_ids = {
            "05_existing_delivery_sha256",
            "05b_delivery_sha256_values",
            "06_invalid_delivery_sha256",
            "07_duplicate_delivery_sha256",
            "07b_duplicate_groups",
            "08_mqtt_without_delivery_sha256",
            "99_preflight_summary",
        }
        unexpected = sorted(ran_ids & forbidden_ids)
        if unexpected:
            fail("missing parent still ran data or summary checks: " + ", ".join(unexpected))
        if not any(statement_needs_parent(statement) for statement in result.skipped):
            fail("runner did not skip checks that need the parent table")
        if not any("99_preflight_summary" in statement for statement in result.skipped):
            fail("runner did not skip 99_preflight_summary")

    with_rollback(conn, body)
    print("PASS missing parent")


def scenario_missing_current_partition(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        name = child_name(month_start())
        conn.execute(
            sql.SQL("ALTER TABLE ingest_rejections DETACH PARTITION {}").format(
                sql.Identifier(name)
            )
        )
        conn.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(name)))
        result = run_preflight(conn, statements)
        if result.severity("02_partitions") != "BLOCKER":
            fail("missing current partition was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS missing current partition")


def scenario_wrong_partition_name(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        name = child_name(month_start())
        conn.execute(
            sql.SQL("ALTER TABLE {} RENAME TO ingest_rejections_wrong").format(
                sql.Identifier(name)
            )
        )
        result = run_preflight(conn, statements)
        if result.severity("02_partitions") != "BLOCKER":
            fail("wrong partition name was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS wrong partition name")


def scenario_name_range_mismatch(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        current = month_start()
        previous = add_months(current, -1)
        conn.execute(
            sql.SQL("ALTER TABLE {} RENAME TO {}").format(
                sql.Identifier(child_name(current)),
                sql.Identifier(child_name(previous) + "_swap"),
            )
        )
        conn.execute(
            sql.SQL("ALTER TABLE {} RENAME TO {}").format(
                sql.Identifier(child_name(previous)),
                sql.Identifier(child_name(current)),
            )
        )
        conn.execute(
            sql.SQL("ALTER TABLE {} RENAME TO {}").format(
                sql.Identifier(child_name(previous) + "_swap"),
                sql.Identifier(child_name(previous)),
            )
        )
        result = run_preflight(conn, statements)
        if result.severity("02_partitions") != "BLOCKER":
            fail("name/range mismatch was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS partition name/range mismatch")


def scenario_wrong_month_length(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        current = month_start()
        nxt = add_months(current, 1)
        current_name = child_name(current)
        next_name = child_name(nxt)
        conn.execute(
            sql.SQL("ALTER TABLE ingest_rejections DETACH PARTITION {}").format(
                sql.Identifier(current_name)
            )
        )
        conn.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(current_name)))
        conn.execute(
            sql.SQL("ALTER TABLE ingest_rejections DETACH PARTITION {}").format(
                sql.Identifier(next_name)
            )
        )
        conn.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(next_name)))
        range_from = canonical_date_literal(current)
        range_to = canonical_date_literal(add_months(current, 2))
        conn.execute(
            sql.SQL(
                "CREATE TABLE {} PARTITION OF ingest_rejections "
                "FOR VALUES FROM ({}) TO ({})"
            ).format(
                sql.Identifier(current_name),
                sql.Literal(range_from),
                sql.Literal(range_to),
            )
        )
        result = run_preflight(conn, statements)
        if result.severity("02_partitions") != "BLOCKER":
            fail("wrong month length was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS wrong month length")


def scenario_default_partition(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(
            "CREATE TABLE ingest_rejections_default "
            "PARTITION OF ingest_rejections DEFAULT"
        )
        result = run_preflight(conn, statements)
        if result.severity("03_default_partition") != "BLOCKER":
            fail("default partition was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS default partition")


def scenario_detach_pending(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute("SET LOCAL allow_system_table_mods = on")
        conn.execute(
            """
            UPDATE pg_inherits
            SET inhdetachpending = true
            WHERE inhrelid = %s::regclass
            """,
            (f"public.{child_name(month_start())}",),
        )
        result = run_preflight(conn, statements)
        if result.severity("02_partitions") != "BLOCKER":
            fail("detach pending was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS detach pending")


def scenario_correct_index_present(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(CREATE_APPROVED_INDEX)
        result = run_preflight(conn, statements)
        if result.severity("04_target_index") != "WARNING":
            fail(f"correct existing index is {result.severity('04_target_index')}")
        if result.severity("09_parent_child_index_links") != "PASS":
            fail("correct index child links failed")
        assert_summary_rules(result, "WARNING")

    with_rollback(conn, body)
    print("PASS correct index present")


def scenario_wrong_index_definition(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(
            f"CREATE INDEX {TARGET_INDEX} ON ingest_rejections (received_at)"
        )
        result = run_preflight(conn, statements)
        if result.severity("04_target_index") != "BLOCKER":
            fail("wrong index definition was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS wrong index definition")


def scenario_index_not_unique(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(
            f"""
            CREATE INDEX {TARGET_INDEX}
            ON ingest_rejections (
                partition_month,
                (detail->>'delivery_sha256')
            )
            WHERE transport = 'mqtt'
              AND detail ? 'delivery_sha256'
            """
        )
        result = run_preflight(conn, statements)
        if result.severity("04_target_index") != "BLOCKER":
            fail("non-unique target index was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS index not unique")


def scenario_wrong_expression(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(
            f"""
            CREATE UNIQUE INDEX {TARGET_INDEX}
            ON ingest_rejections (
                partition_month,
                (detail->>'other_hash')
            )
            WHERE transport = 'mqtt'
              AND detail ? 'delivery_sha256'
            """
        )
        result = run_preflight(conn, statements)
        if result.severity("04_target_index") != "BLOCKER":
            fail("wrong index expression was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS wrong index expression")


def scenario_wrong_predicate(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(
            f"""
            CREATE UNIQUE INDEX {TARGET_INDEX}
            ON ingest_rejections (
                partition_month,
                (detail->>'delivery_sha256')
            )
            WHERE transport = 'https'
              AND detail ? 'delivery_sha256'
            """
        )
        result = run_preflight(conn, statements)
        if result.severity("04_target_index") != "BLOCKER":
            fail("wrong index predicate was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS wrong index predicate")


def scenario_invalid_parent_index(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(CREATE_APPROVED_INDEX)
        conn.execute("SET LOCAL allow_system_table_mods = on")
        conn.execute(
            """
            UPDATE pg_index
            SET indisvalid = false
            WHERE indexrelid = %s::regclass
            """,
            (f"public.{TARGET_INDEX}",),
        )
        result = run_preflight(conn, statements)
        if result.severity("04_target_index") != "BLOCKER":
            fail("invalid parent index was not BLOCKER")
        if result.severity("10_index_validity") != "BLOCKER":
            fail("invalid parent index validity was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS invalid parent index")


def scenario_unready_parent_index(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(CREATE_APPROVED_INDEX)
        conn.execute("SET LOCAL allow_system_table_mods = on")
        conn.execute(
            """
            UPDATE pg_index
            SET indisready = false
            WHERE indexrelid = %s::regclass
            """,
            (f"public.{TARGET_INDEX}",),
        )
        result = run_preflight(conn, statements)
        if result.severity("10_index_validity") != "BLOCKER":
            fail("unready parent index was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS unready parent index")


def scenario_missing_child_index(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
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
        if not children:
            fail("ingest_rejections has no partitions")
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
        omitted_link = conn.execute(
            """
            SELECT child_idx.relname
            FROM pg_class AS child_tbl
            JOIN pg_index AS child_meta ON child_meta.indrelid = child_tbl.oid
            JOIN pg_class AS child_idx ON child_idx.oid = child_meta.indexrelid
            JOIN pg_inherits AS index_inheritance
              ON index_inheritance.inhrelid = child_idx.oid
            WHERE child_tbl.relname = %s
              AND index_inheritance.inhparent = %s::regclass
            """,
            (omitted, f"public.{TARGET_INDEX}"),
        ).fetchone()
        if omitted_link is not None:
            fail(f"omitted partition still has attached child index {omitted_link[0]}")
        parent_valid = conn.execute(
            """
            SELECT i.indisvalid, i.indisready, i.indislive
            FROM pg_index AS i
            WHERE i.indexrelid = %s::regclass
            """,
            (f"public.{TARGET_INDEX}",),
        ).fetchone()
        if parent_valid is None:
            fail("parent unique index is missing")
        if parent_valid[0]:
            fail("parent unique index remained valid without every child index")
        result = run_preflight(conn, statements)
        if result.severity("09_parent_child_index_links") != "BLOCKER":
            fail("missing child index link was not BLOCKER")
        if result.severity("09b_index_link_detail") != "BLOCKER":
            fail("missing child index detail was not BLOCKER")
        if result.severity("04_target_index") != "BLOCKER":
            fail("invalid parent index was not BLOCKER")
        if result.severity("10_index_validity") != "BLOCKER":
            fail("index validity check was not BLOCKER")
        if result.severity("99_preflight_summary") != "BLOCKER":
            fail("summary was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS missing child index")


def scenario_child_index_wrong_table(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(CREATE_APPROVED_INDEX)
        child_index = current_child_index(conn)
        other = conn.execute(
            """
            SELECT child.relname
            FROM pg_inherits AS inheritance
            JOIN pg_class AS child ON child.oid = inheritance.inhrelid
            WHERE inheritance.inhparent = 'public.ingest_payloads'::regclass
            ORDER BY child.relname
            LIMIT 1
            """
        ).fetchone()
        if other is None:
            fail("no ingest_payloads partition available")
        conn.execute("SET LOCAL allow_system_table_mods = on")
        conn.execute(
            """
            UPDATE pg_index
            SET indrelid = %s::regclass
            WHERE indexrelid = %s::regclass
            """,
            (f"public.{other[0]}", f"public.{child_index}"),
        )
        result = run_preflight(conn, statements)
        if result.severity("09_parent_child_index_links") != "BLOCKER":
            fail("child index on another table was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS child index belongs to another table")


def scenario_child_index_not_unique(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(CREATE_APPROVED_INDEX)
        child_index = current_child_index(conn)
        conn.execute("SET LOCAL allow_system_table_mods = on")
        conn.execute(
            """
            UPDATE pg_index
            SET indisunique = false
            WHERE indexrelid = %s::regclass
            """,
            (f"public.{child_index}",),
        )
        result = run_preflight(conn, statements)
        if result.severity("09_parent_child_index_links") != "BLOCKER":
            fail("non-unique child index was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS child index not unique")


def scenario_invalid_child_index(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(CREATE_APPROVED_INDEX)
        child_index = current_child_index(conn)
        conn.execute("SET LOCAL allow_system_table_mods = on")
        conn.execute(
            """
            UPDATE pg_index
            SET indisvalid = false
            WHERE indexrelid = %s::regclass
            """,
            (f"public.{child_index}",),
        )
        result = run_preflight(conn, statements)
        if result.severity("09_parent_child_index_links") != "BLOCKER":
            fail("invalid child index was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS invalid child index")


def scenario_unready_child_index(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        conn.execute(CREATE_APPROVED_INDEX)
        child_index = current_child_index(conn)
        conn.execute("SET LOCAL allow_system_table_mods = on")
        conn.execute(
            """
            UPDATE pg_index
            SET indisready = false
            WHERE indexrelid = %s::regclass
            """,
            (f"public.{child_index}",),
        )
        result = run_preflight(conn, statements)
        if result.severity("09_parent_child_index_links") != "BLOCKER":
            fail("unready child index was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS unready child index")


def scenario_valid_hash(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        insert_rejection(
            conn,
            transport="mqtt",
            detail={"delivery_sha256": VALID_HASH},
        )
        result = run_preflight(conn, statements)
        if result.severity("05_existing_delivery_sha256") != "WARNING":
            fail("valid hash was not WARNING")
        if result.severity("06_invalid_delivery_sha256") != "PASS":
            fail("valid hash was treated as invalid")
        assert_summary_rules(result, "WARNING")

    with_rollback(conn, body)
    print("PASS valid hash warning")


def scenario_invalid_hash_format(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        insert_rejection(
            conn,
            transport="mqtt",
            detail={"delivery_sha256": "NOT-A-HASH"},
        )
        result = run_preflight(conn, statements)
        if result.severity("06_invalid_delivery_sha256") != "BLOCKER":
            fail("invalid hash format was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS invalid hash format")


def scenario_hash_not_string(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        insert_rejection(
            conn,
            transport="mqtt",
            detail={"delivery_sha256": 123},
        )
        result = run_preflight(conn, statements)
        if result.severity("06_invalid_delivery_sha256") != "BLOCKER":
            fail("non-string hash was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS hash is not a JSON string")


def scenario_duplicate_hash(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        insert_rejection(conn, transport="mqtt", detail={"delivery_sha256": VALID_HASH})
        insert_rejection(conn, transport="mqtt", detail={"delivery_sha256": VALID_HASH})
        result = run_preflight(conn, statements)
        if result.severity("07_duplicate_delivery_sha256") != "BLOCKER":
            fail("duplicate hash was not BLOCKER")
        assert_summary_rules(result, "BLOCKER")

    with_rollback(conn, body)
    print("PASS duplicate hash")


def scenario_mqtt_without_hash(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        insert_rejection(conn, transport="mqtt", detail={"size_bytes": 12})
        result = run_preflight(conn, statements)
        if result.severity("08_mqtt_without_delivery_sha256") != "WARNING":
            fail("mqtt row without hash was not WARNING")
        assert_summary_rules(result, "WARNING")

    with_rollback(conn, body)
    print("PASS mqtt without hash")


def scenario_hash_other_transport(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        ensure_previous_month(conn)
        insert_rejection(
            conn,
            transport="https",
            detail={"delivery_sha256": OTHER_HASH},
        )
        result = run_preflight(conn, statements)
        if result.severity("05_existing_delivery_sha256") != "WARNING":
            fail("hash on another transport was not WARNING")
        if result.severity("07_duplicate_delivery_sha256") != "PASS":
            fail("https hash was treated as mqtt duplicate")
        assert_summary_rules(result, "WARNING")

    with_rollback(conn, body)
    print("PASS hash on another transport")


def scenario_missing_previous_month(conn, statements):
    def body():
        conn.execute("DELETE FROM ingest_rejections")
        previous = child_name(add_months(month_start(), -1))
        exists = conn.execute("SELECT to_regclass(%s)", (f"public.{previous}",)).fetchone()[0]
        if exists is not None:
            conn.execute(
                sql.SQL("ALTER TABLE ingest_rejections DETACH PARTITION {}").format(
                    sql.Identifier(previous)
                )
            )
            conn.execute(sql.SQL("DROP TABLE {}").format(sql.Identifier(previous)))
        result = run_preflight(conn, statements)
        if result.severity("02_partitions") != "WARNING":
            fail("missing previous month was not WARNING")
        assert_summary_rules(result, "WARNING")

    with_rollback(conn, body)
    print("PASS missing previous month warning")


def main():
    statements = load_preflight()
    scenario_select_only(statements)
    with psycopg.connect(URL) as conn:
        scenario_isolation(conn)
        scenario_happy_path(conn, statements)
        scenario_missing_parent(conn, statements)
        scenario_missing_current_partition(conn, statements)
        scenario_wrong_partition_name(conn, statements)
        scenario_name_range_mismatch(conn, statements)
        scenario_wrong_month_length(conn, statements)
        scenario_default_partition(conn, statements)
        scenario_detach_pending(conn, statements)
        scenario_correct_index_present(conn, statements)
        scenario_wrong_index_definition(conn, statements)
        scenario_index_not_unique(conn, statements)
        scenario_wrong_expression(conn, statements)
        scenario_wrong_predicate(conn, statements)
        scenario_invalid_parent_index(conn, statements)
        scenario_unready_parent_index(conn, statements)
        scenario_missing_child_index(conn, statements)
        scenario_child_index_wrong_table(conn, statements)
        scenario_child_index_not_unique(conn, statements)
        scenario_invalid_child_index(conn, statements)
        scenario_unready_child_index(conn, statements)
        scenario_valid_hash(conn, statements)
        scenario_invalid_hash_format(conn, statements)
        scenario_hash_not_string(conn, statements)
        scenario_duplicate_hash(conn, statements)
        scenario_mqtt_without_hash(conn, statements)
        scenario_hash_other_transport(conn, statements)
        scenario_missing_previous_month(conn, statements)
        leftover = conn.execute(
            "SELECT to_regclass('public.ingest_rejections')"
        ).fetchone()[0]
        if leftover is None:
            fail("ingest_rejections was not restored after rollback")
        version = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        if version != (HEAD,):
            fail(f"alembic version after tests is {version}")
    print("INGEST_REJECTIONS_PREFLIGHT_TESTS_OK")


if __name__ == "__main__":
    try:
        main()
    except psycopg.Error as exc:
        fail(str(exc))
