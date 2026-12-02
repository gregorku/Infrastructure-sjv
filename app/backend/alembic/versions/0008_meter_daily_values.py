"""R39 M1: empty meter_daily_values table, integrity trigger, grants.

Revision ID: 0008_meter_daily_values
Revises: 0007_source_time_uint
Create Date: 2026-12-02
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import meter_daily_values
from sjv_db.sql_script import sql_statements

revision = "0008_meter_daily_values"
down_revision = "0007_source_time_uint"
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
    SchemaGenerator(bind.dialect, bind, checkfirst=True).traverse_single(meter_daily_values)
    _execute_script("0008_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
