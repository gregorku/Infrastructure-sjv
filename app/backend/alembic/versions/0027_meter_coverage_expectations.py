"""D3, R41/N1: expected radio coverage of meters by receivers.

Revision ID: 0027_meter_coverage_expectations
Revises: 0026_meter_diagnostics
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import meter_coverage_expectations
from sjv_db.sql_script import sql_statements

revision = "0027_meter_coverage_expectations"
down_revision = "0026_meter_diagnostics"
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
    for table in (meter_coverage_expectations,):
        generator.traverse_single(table)
    _execute_script("0027_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
