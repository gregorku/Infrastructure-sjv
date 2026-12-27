"""Receiver provisioning role sjv_provision and its table grants.

Revision ID: 0034_provision_role
Revises: 0033_meter_registry_api
Create Date: 2026-12-27
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0034_provision_role"
down_revision = "0033_meter_registry_api"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    # CREATE ROLE and ALTER ROLE need the connecting migration user.
    # sjv_owner is NOCREATEROLE. The operational migration still logs in as
    # sjv_bootstrap and does not use that superuser as the provisioning identity.
    _execute_script("0034_pre.sql")
    op.execute("SET ROLE sjv_owner")
    _execute_script("0034_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
