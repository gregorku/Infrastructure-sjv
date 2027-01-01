"""Offline D5 decode role sjv_decode_d5 and its read-only grants.

Revision ID: 0042_decode_d5_role
Revises: 0041_meter_installation_display
Create Date: 2027-01-01
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0042_decode_d5_role"
down_revision = "0041_meter_installation_display"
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
    # sjv_bootstrap and does not use that superuser as the D5 identity.
    _execute_script("0042_pre.sql")
    op.execute("SET ROLE sjv_owner")
    _execute_script("0042_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
