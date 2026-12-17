"""R41 N1 / D3: meter_coverage_expectations (building/zone/individual).

Revision ID: 0027_meter_coverage
Revises: 0026_meter_diagnostics
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import meter_coverage_expectations
from sjv_db.sql_script import sql_statements

revision = "0027_meter_coverage"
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
    SchemaGenerator(bind.dialect, bind, checkfirst=True).traverse_single(meter_coverage_expectations)
    _execute_script("0027_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
