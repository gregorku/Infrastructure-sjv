"""Restrict offline D5 AES lookup to the approved telegram allowlist.

Revision ID: 0043_decode_d5_allowlist
Revises: 0042_decode_d5_role
Create Date: 2027-01-01
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0043_decode_d5_allowlist"
down_revision = "0042_decode_d5_role"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    _execute_script("0043_pre.sql")
    op.execute("SET ROLE sjv_owner")
    _execute_script("0043_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
