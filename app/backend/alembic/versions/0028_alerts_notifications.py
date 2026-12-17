"""R41/M2, M3, M9, M13, N2: alert rules, instances and notifications.

Revision ID: 0028_alerts_notifications
Revises: 0027_meter_coverage_expectations
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import (
    alert_instances,
    alert_rules,
    notifications,
)
from sjv_db.sql_script import sql_statements

revision = "0028_alerts_notifications"
down_revision = "0027_meter_coverage_expectations"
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
    for table in (alert_rules, alert_instances, notifications):
        generator.traverse_single(table)
    _execute_script("0028_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
