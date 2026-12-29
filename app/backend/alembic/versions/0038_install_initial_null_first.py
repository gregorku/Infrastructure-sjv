"""Allow NULL initial_value only on a meter's first historical installation.

Revision ID: 0038_install_initial_null_first
Revises: 0037_install_initial_nullable
Create Date: 2026-12-29
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0038_install_initial_null_first"
down_revision = "0037_install_initial_nullable"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0038_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
