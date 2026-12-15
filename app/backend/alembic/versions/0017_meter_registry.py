"""R31 B4: meters.model, unique non-NULL wmbus_id, nameplate stream.

No separate verified-state column: uniqueness applies to every non-NULL
W-MBus ID. Registration (import/manual) establishes the nameplate binding.

Revision ID: 0017_meter_registry
Revises: 0016_meter_verifications
Create Date: 2026-12-15
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0017_meter_registry"
down_revision = "0016_meter_verifications"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0017_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
