"""Unique MQTT delivery hash index on ingest_rejections.

Revision ID: 0031_ingest_rejections_mqtt_delivery
Revises: 0030_ingest_raw_queue
Create Date: 2026-12-19
"""

from pathlib import Path

from alembic import op

from sjv_db.sql_script import sql_statements

revision = "0031_ingest_rejections_mqtt_delivery"
down_revision = "0030_ingest_raw_queue"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    # Alembic 1.20 stores version_num as VARCHAR(32). This revision id is 36
    # characters, matching the requested migration name. Widen before Alembic
    # writes alembic_version. The connecting migration role owns that table.
    op.execute(
        "ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(64)"
    )
    op.execute("SET ROLE sjv_owner")
    _execute_script("0031_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
