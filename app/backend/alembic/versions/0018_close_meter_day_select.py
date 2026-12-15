"""Grant sjv_maintenance SELECT needed by sjv_close_meter_day (invoker).

Revision ID: 0018_close_meter_day_select
Revises: 0017_meter_registry
Create Date: 2026-12-15
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0018_close_meter_day_select"
down_revision = "0017_meter_registry"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0018_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
