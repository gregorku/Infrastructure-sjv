"""R39 M3: daily close fills day gaps; reading INSERT for worker and api.

Revision ID: 0029_daily_close_gapfill
Revises: 0028_alerts_notifications
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0029_daily_close_gapfill"
down_revision = "0028_alerts_notifications"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0029_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
