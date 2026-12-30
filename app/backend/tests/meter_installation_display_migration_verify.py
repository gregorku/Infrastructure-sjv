"""Verify meter_installations display columns across revisions 0014 and 0041.

Intended isolated upgrade path:
1. empty database -> alembic upgrade 0014_meter_installations
   meter_installations exists without display_name and display_order
2. alembic upgrade 0041_meter_installation_display
   both columns, CHECK constraints and the open-order unique index exist

This script inspects the currently applied revision. It does not migrate
and uses the same SJV_DATABASE_URL that the isolated harness gives Alembic.
"""

from __future__ import annotations

import os

import psycopg

REV_0014 = "0014_meter_installations"
REV_0041 = "0041_meter_installation_display"
DISPLAY_COLUMNS = ("display_name", "display_order")
HEAD_CONSTRAINTS = (
    "ck_meter_installations_display_name",
    "ck_meter_installations_display_order",
)
HEAD_INDEX = "uq_meter_installations_open_apartment_display_order"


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


def installation_columns(conn):
    rows = conn.execute(
        """
        SELECT column_name, data_type, is_nullable
          FROM information_schema.columns
         WHERE table_schema = 'public'
           AND table_name = 'meter_installations'
         ORDER BY ordinal_position
        """
    ).fetchall()
    if not rows:
        fail("meter_installations is missing")
    return {name: (data_type, nullable) for name, data_type, nullable in rows}


def constraint_names(conn):
    rows = conn.execute(
        """
        SELECT c.conname
          FROM pg_constraint AS c
         WHERE c.conrelid = 'public.meter_installations'::regclass
        """
    ).fetchall()
    return {row[0] for row in rows}


def index_names(conn):
    rows = conn.execute(
        """
        SELECT indexname
          FROM pg_indexes
         WHERE schemaname = 'public'
           AND tablename = 'meter_installations'
        """
    ).fetchall()
    return {row[0] for row in rows}


def assert_0014_shape(conn):
    columns = installation_columns(conn)
    for name in DISPLAY_COLUMNS:
        if name in columns:
            fail(f"0014 meter_installations already has {name}")
    initial = columns.get("initial_value")
    if initial != ("numeric", "NO"):
        fail(f"0014 initial_value shape is {initial}, expected numeric NOT NULL")
    names = constraint_names(conn)
    if "ck_meter_installations_removed_after_installed" not in names:
        fail("0014 removed_after_installed CHECK is missing")
    if "ex_meter_installations_meter_overlap" not in names:
        fail("0014 overlap exclusion is missing")
    for name in HEAD_CONSTRAINTS:
        if name in names:
            fail(f"0014 already has {name}")
    if HEAD_INDEX in index_names(conn):
        fail(f"0014 already has {HEAD_INDEX}")
    print("PASS 0014 meter_installations has no display_name or display_order")


def assert_0041_shape(conn):
    columns = installation_columns(conn)
    if columns.get("display_name") != ("text", "YES"):
        fail(f"0041 display_name shape is {columns.get('display_name')}")
    if columns.get("display_order") != ("smallint", "YES"):
        fail(f"0041 display_order shape is {columns.get('display_order')}")
    names = constraint_names(conn)
    for name in HEAD_CONSTRAINTS:
        if name not in names:
            fail(f"0041 is missing {name}")
    if HEAD_INDEX not in index_names(conn):
        fail(f"0041 is missing {HEAD_INDEX}")
    print("PASS 0041 added display_name and display_order")


def main():
    with psycopg.connect(database_url()) as conn:
        revision = current_revision(conn)
        if revision == REV_0014:
            assert_0014_shape(conn)
            return
        if revision == REV_0041:
            assert_0041_shape(conn)
            return
        fail(
            "expected alembic revision "
            f"{REV_0014} or {REV_0041}, got {revision}"
        )


if __name__ == "__main__":
    main()
