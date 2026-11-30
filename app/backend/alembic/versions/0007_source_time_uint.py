"""Align age_ms / tx_boot / tx_uptime_ms with Python uint32/uint64 ranges.

Revision ID: 0007_source_time_uint
Revises: 0006_esp_o4b
Create Date: 2026-11-30
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0007_source_time_uint"
down_revision = "0006_esp_o4b"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0007_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
