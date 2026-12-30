"""Display name and order of a meter installation position.

Revision ID: 0041_meter_installation_display
Revises: 0040_meter_aes_key_history
Create Date: 2026-12-30
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0041_meter_installation_display"
down_revision = "0040_meter_aes_key_history"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0041_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
