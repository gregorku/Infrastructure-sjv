"""R31 dependency: minimal users table for created_by FKs.

Revision ID: 0013_users
Revises: 0012_buildings_apartments
Create Date: 2026-12-15
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import users
from sjv_db.sql_script import sql_statements

revision = "0013_users"
down_revision = "0012_buildings_apartments"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    # Extensions require privileges beyond sjv_owner (same pattern as 0001_pre).
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute("SET ROLE sjv_owner")
    bind = op.get_bind()
    SchemaGenerator(bind.dialect, bind, checkfirst=True).traverse_single(users)
    _execute_script("0013_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
