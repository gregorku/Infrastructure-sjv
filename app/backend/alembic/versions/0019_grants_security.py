"""Grants and secret-column restrictions for collector, worker and readonly.

Revision ID: 0019_grants_security
Revises: 0018_close_meter_day_select
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0019_grants_security"
down_revision = "0018_close_meter_day_select"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0019_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
