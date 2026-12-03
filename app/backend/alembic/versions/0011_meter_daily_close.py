"""R39 M3: sjv_close_meter_day + recompute queue consumer (Q11 A).

Revision ID: 0011_meter_daily_close
Revises: 0010_raw_telegram_daily
Create Date: 2026-12-03
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0011_meter_daily_close"
down_revision = "0010_raw_telegram_daily"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0011_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
