"""Isolated checks for 0040 AES audit_logs index ensure paths.

Runs only inside the isolated harness on a throwaway database. It does not
use the live database. Scenario commands:

- prepare-exist: 0039 already has the three approved indexes
- prepare-missing: drop those indexes to simulate a historical 0039 database
- prepare-wrong: replace them with the same names and a non-default operator class
- verify-present: 0040 left or created the approved indexes
- verify-rejected: 0040 refused the wrong definition and left it unchanged
"""

from __future__ import annotations

import os
import sys

import psycopg

AES_INDEXES = (
    (
        "uq_audit_logs_meter_aes_insert_request_id",
        "meter.aes.insert",
    ),
    (
        "uq_audit_logs_meter_aes_rotate_request_id",
        "meter.aes.rotate",
    ),
    (
        "uq_audit_logs_meter_aes_document_request_id",
        "meter.aes.document_validity",
    ),
)
ALLOWED_DATABASES = {
    "prepare-exist": "sjv_t_aes_idx_ok",
    "prepare-missing": "sjv_t_aes_idx_gap",
    "prepare-wrong": "sjv_t_aes_idx_bad",
    "verify-present-ok": "sjv_t_aes_idx_ok",
    "verify-present-gap": "sjv_t_aes_idx_gap",
    "verify-rejected": "sjv_t_aes_idx_bad",
}
REV_0039 = "0039_install_initial_lock_all"
REV_0040 = "0040_meter_aes_key_history"


def fail(message):
    raise SystemExit(message)


def database_url():
    raw = os.environ.get("SJV_DATABASE_URL")
    if raw is None or raw.strip() == "":
        fail("SJV_DATABASE_URL is missing")
    return raw.replace("postgresql+psycopg://", "postgresql://", 1)


def current_revision(conn):
    row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    if row is None:
        fail("alembic_version is empty")
    return row[0]


def require_database(conn, command):
    expected = ALLOWED_DATABASES[command]
    actual = conn.execute("SELECT current_database()").fetchone()[0]
    if actual != expected:
        fail(f"{command} refused database {actual}, expected {expected}")


def require_revision(conn, expected):
    actual = current_revision(conn)
    if actual != expected:
        fail(f"expected alembic revision {expected}, got {actual}")


def index_row(conn, name):
    return conn.execute(
        """
        SELECT
            index_data.indisunique,
            index_data.indisprimary,
            index_data.indisexclusion,
            index_data.indimmediate,
            index_data.indnullsnotdistinct,
            access_method.amname,
            index_data.indnkeyatts,
            index_data.indnatts,
            index_data.indoption[0],
            opclass.opcname,
            opclass.opcdefault,
            pg_get_indexdef(index_class.oid),
            pg_get_expr(index_data.indpred, index_data.indrelid, true)
          FROM pg_class AS index_class
          JOIN pg_namespace AS index_ns
            ON index_ns.oid = index_class.relnamespace
          JOIN pg_index AS index_data
            ON index_data.indexrelid = index_class.oid
          JOIN pg_am AS access_method
            ON access_method.oid = index_class.relam
          JOIN pg_opclass AS opclass
            ON opclass.oid = index_data.indclass[0]
         WHERE index_ns.nspname = 'public'
           AND index_class.relname = %s
           AND index_class.relkind = 'i'
        """,
        (name,),
    ).fetchone()


def assert_approved_index(conn, name, action):
    row = index_row(conn, name)
    if row is None:
        fail(f"approved index {name} is missing")
    (
        unique,
        primary,
        exclusion,
        immediate,
        nulls_not_distinct,
        amname,
        nkeyatts,
        natts,
        indoption,
        opcname,
        opcdefault,
        indexdef,
        predicate,
    ) = row
    if unique is not True:
        fail(f"{name} is not unique")
    if primary is not False:
        fail(f"{name} is a primary index")
    if exclusion is not False:
        fail(f"{name} is an exclusion index")
    if immediate is not True:
        fail(f"{name} is not immediate")
    if nulls_not_distinct is not False:
        fail(f"{name} does not use NULLS DISTINCT")
    if amname != "btree":
        fail(f"{name} access method is {amname}")
    if nkeyatts != 1 or natts != 1:
        fail(f"{name} key shape is {nkeyatts}/{natts}")
    if indoption != 0:
        fail(f"{name} indoption is {indoption}")
    if opcdefault is not True:
        fail(f"{name} operator class {opcname} is not the default")
    if "text_pattern_ops" in indexdef or " DESC" in indexdef:
        fail(f"{name} definition is not the approved default btree: {indexdef}")
    expected_pred = f"action = '{action}' AND request_id IS NOT NULL"
    reversed_pred = f"request_id IS NOT NULL AND action = '{action}'"
    normalized = " ".join(
        (predicate or "")
        .replace("::text", "")
        .replace("(", " ")
        .replace(")", " ")
        .split()
    )
    if normalized not in {expected_pred, reversed_pred}:
        fail(f"{name} predicate is {predicate}")
    print(f"PASS approved index {name}")


def drop_aes_indexes(conn):
    for name, _action in AES_INDEXES:
        conn.execute(f"DROP INDEX IF EXISTS public.{name}")


def prepare_exist(conn):
    require_revision(conn, REV_0039)
    for name, action in AES_INDEXES:
        assert_approved_index(conn, name, action)
    print("PASS 0039 already has the three approved AES audit indexes")


def prepare_missing(conn):
    require_revision(conn, REV_0039)
    drop_aes_indexes(conn)
    for name, _action in AES_INDEXES:
        if index_row(conn, name) is not None:
            fail(f"{name} is still present after the historical drop")
    print("PASS 0039 AES audit indexes are absent")


def prepare_wrong(conn):
    require_revision(conn, REV_0039)
    drop_aes_indexes(conn)
    for name, action in AES_INDEXES:
        conn.execute(
            f"""
            CREATE UNIQUE INDEX {name}
                ON public.audit_logs (request_id text_pattern_ops)
                WHERE action = '{action}'
                  AND request_id IS NOT NULL
            """
        )
        row = index_row(conn, name)
        if row is None or row[9] != "text_pattern_ops":
            fail(f"{name} was not replaced with text_pattern_ops")
    print("PASS 0039 AES audit indexes have a non-default operator class")


def verify_present(conn):
    require_revision(conn, REV_0040)
    for name, action in AES_INDEXES:
        assert_approved_index(conn, name, action)
    print("PASS 0040 left or created the three approved AES audit indexes")


def verify_rejected(conn):
    require_revision(conn, REV_0039)
    meter_aes = conn.execute("SELECT to_regclass('public.meter_aes_keys')").fetchone()[0]
    if meter_aes is not None:
        fail("0040 left meter_aes_keys after rejecting the wrong AES audit indexes")
    for name, _action in AES_INDEXES:
        row = index_row(conn, name)
        if row is None:
            fail(f"0040 removed wrong index {name}")
        if row[9] != "text_pattern_ops":
            fail(f"0040 changed wrong index {name} to {row[9]}")
    print("PASS 0040 rejected the wrong AES audit indexes and left them unchanged")


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ALLOWED_DATABASES:
        fail(
            "usage: meter_aes_audit_index_upgrade_verify.py "
            + "|".join(ALLOWED_DATABASES)
        )
    command = sys.argv[1]
    with psycopg.connect(database_url(), autocommit=True) as conn:
        require_database(conn, command)
        if command == "prepare-exist":
            prepare_exist(conn)
            return
        if command == "prepare-missing":
            prepare_missing(conn)
            return
        if command == "prepare-wrong":
            prepare_wrong(conn)
            return
        if command in {"verify-present-ok", "verify-present-gap"}:
            verify_present(conn)
            return
        verify_rejected(conn)


if __name__ == "__main__":
    main()
