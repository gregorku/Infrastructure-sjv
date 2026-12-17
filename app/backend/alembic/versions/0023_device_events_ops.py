"""Device events index, heartbeat UPDATE grants, 12m retain already in 0021.

Revision ID: 0023_device_events_ops
Revises: 0022_device_telemetry
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0023_device_events_ops"
down_revision = "0022_device_telemetry"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0023_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
