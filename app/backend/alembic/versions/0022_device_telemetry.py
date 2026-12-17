"""R36/R41 M4: device_telemetry month partitions and telemetry message kind.

Revision ID: 0022_device_telemetry
Revises: 0021_retention_tiers
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import device_telemetry
from sjv_db.sql_script import sql_statements

revision = "0022_device_telemetry"
down_revision = "0021_retention_tiers"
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
    SchemaGenerator(bind.dialect, bind, checkfirst=True).traverse_single(device_telemetry)
    _execute_script("0022_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
