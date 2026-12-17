"""R3: authoritative source stream per meter over time.

Revision ID: 0025_meter_source_assignments
Revises: 0024_rbac
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import meter_source_assignments
from sjv_db.sql_script import sql_statements

revision = "0025_meter_source_assignments"
down_revision = "0024_rbac"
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
    for table in (meter_source_assignments,):
        generator.traverse_single(table)
    _execute_script("0025_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
