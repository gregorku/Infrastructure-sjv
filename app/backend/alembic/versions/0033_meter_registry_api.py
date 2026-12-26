"""Meter registry API grants, lock function and register request_id index.

Revision ID: 0033_meter_registry_api
Revises: 0032_building_entrances
Create Date: 2026-12-26
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0033_meter_registry_api"
down_revision = "0032_building_entrances"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0033_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
