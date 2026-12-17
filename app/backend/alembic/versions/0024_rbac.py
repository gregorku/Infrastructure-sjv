"""D2/D3/D4: RBAC, apartment membership, audit chain, sessions, login attempts, zones.

Revision ID: 0024_rbac
Revises: 0023_device_events
Create Date: 2026-12-17
"""

from pathlib import Path

from alembic import op
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.metadata import (
    apartment_members,
    audit_logs,
    login_attempts,
    permissions,
    role_permissions,
    roles,
    sessions,
    user_roles,
    zones,
)
from sjv_db.sql_script import sql_statements

revision = "0024_rbac"
down_revision = "0023_device_events"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    # apartment_members needs gist equality on bigint. 0001 already created the
    # extension; this runs before SET ROLE because sjv_owner cannot create it.
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("SET ROLE sjv_owner")
    bind = op.get_bind()
    generator = SchemaGenerator(bind.dialect, bind, checkfirst=True)
    for table in (
        roles,
        permissions,
        role_permissions,
        user_roles,
        apartment_members,
        audit_logs,
        sessions,
        login_attempts,
        zones,
    ):
        generator.traverse_single(table)
    _execute_script("0024_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
