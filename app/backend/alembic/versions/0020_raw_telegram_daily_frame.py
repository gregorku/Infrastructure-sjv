"""D1: raw_telegram_daily keeps the original CRC-valid frame; DEFINER upsert.

Revision ID: 0020_raw_telegram_daily_frame
Revises: 0019_grants_security
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0020_raw_telegram_daily_frame"
down_revision = "0019_grants_security"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0020_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
