"""Allow undocumented initial_value on the first historical installation.

Revision ID: 0037_install_initial_nullable
Revises: 0036_sontex_hca_storage
Create Date: 2026-12-29
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0037_install_initial_nullable"
down_revision = "0036_sontex_hca_storage"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0037_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
