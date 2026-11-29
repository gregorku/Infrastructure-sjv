"""Allow content_mismatch on ingest_receipts.status (R37-O1).

Revision ID: 0005_receipt_content_mismatch
Revises: 0004_receipt_status_update
Create Date: 2026-11-29
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0005_receipt_content_mismatch"
down_revision = "0004_receipt_status_update"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    _execute_script("0005_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
