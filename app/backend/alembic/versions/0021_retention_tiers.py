"""Retention tiers: 36m payloads/receipts/telemetry, 60d keys, raw keeper gate, 12m events.

Revision ID: 0021_retention_tiers
Revises: 0020_raw_telegram_daily_frame
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0021_retention_tiers"
down_revision = "0020_raw_telegram_daily_frame"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0021_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
