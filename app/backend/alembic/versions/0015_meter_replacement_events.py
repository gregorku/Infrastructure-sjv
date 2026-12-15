"""R31 B3: meter_replacement_events and deferred integrity trigger.

Revision ID: 0015_meter_replacement_events
Revises: 0014_meter_installations
Create Date: 2026-12-15
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import meter_replacement_events
from sjv_db.sql_script import sql_statements

revision = "0015_meter_replacement_events"
down_revision = "0014_meter_installations"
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
        meter_replacement_events
    )
    _execute_script("0015_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
