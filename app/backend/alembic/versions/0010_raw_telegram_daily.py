"""R39 M2: raw_telegram_daily keeper table and grants.

Revision ID: 0010_raw_telegram_daily
Revises: 0009_meter_daily_recompute
Create Date: 2026-12-03
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import raw_telegram_daily
from sjv_db.sql_script import sql_statements

revision = "0010_raw_telegram_daily"
down_revision = "0009_meter_daily_recompute"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    bind = op.get_bind()
    SchemaGenerator(bind.dialect, bind, checkfirst=True).traverse_single(raw_telegram_daily)
    _execute_script("0010_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
