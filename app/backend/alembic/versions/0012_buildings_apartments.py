"""R31: buildings and apartments.

Revision ID: 0012_buildings_apartments
Revises: 0011_meter_daily_close
Create Date: 2026-12-15
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import apartments, buildings
from sjv_db.sql_script import sql_statements

revision = "0012_buildings_apartments"
down_revision = "0011_meter_daily_close"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    bind = op.get_bind()
    generator = SchemaGenerator(bind.dialect, bind, checkfirst=True)
    generator.traverse_single(buildings)
    generator.traverse_single(apartments)
    _execute_script("0012_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
