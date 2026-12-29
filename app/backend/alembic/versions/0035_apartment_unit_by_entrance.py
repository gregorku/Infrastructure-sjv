"""Apartment unit uniqueness by entrance, with unmapped and mixed-state guards.

Revision ID: 0035_apartment_unit_by_entrance
Revises: 0034_provision_role
Create Date: 2026-12-29
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0035_apartment_unit_by_entrance"
down_revision = "0034_provision_role"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0035_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
