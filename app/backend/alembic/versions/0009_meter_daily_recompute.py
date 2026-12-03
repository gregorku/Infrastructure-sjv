"""R39 M1b: meter_daily_recompute_requests queue and enqueue helper.

Revision ID: 0009_meter_daily_recompute
Revises: 0008_meter_daily_values
Create Date: 2026-12-03
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import meter_daily_recompute_requests
from sjv_db.sql_script import sql_statements

revision = "0009_meter_daily_recompute"
down_revision = "0008_meter_daily_values"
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
    SchemaGenerator(bind.dialect, bind, checkfirst=True).traverse_single(
        meter_daily_recompute_requests
    )
    _execute_script("0009_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
