"""R41/M17, M18, N3: meter diagnostic state and history.

Revision ID: 0026_meter_diagnostics
Revises: 0025_meter_source_assignments
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import meter_diagnostic_history, meter_diagnostic_state
from sjv_db.sql_script import sql_statements

revision = "0026_meter_diagnostics"
down_revision = "0025_meter_source_assignments"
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
    for table in (meter_diagnostic_state, meter_diagnostic_history):
        generator.traverse_single(table)
    _execute_script("0026_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
