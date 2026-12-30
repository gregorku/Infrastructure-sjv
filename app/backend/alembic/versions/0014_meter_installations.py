"""R31 B2: meter_installations with overlap exclusion.

Revision ID: 0014_meter_installations
Revises: 0013_users
Create Date: 2026-12-15
"""

from pathlib import Path

from alembic import op
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    MetaData,
    Numeric,
    Table,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.sql.ddl import SchemaGenerator

from sjv_db.sql_script import sql_statements

revision = "0014_meter_installations"
down_revision = "0013_users"
branch_labels = None
depends_on = None

_HERE = Path(__file__).resolve().parent

# Frozen copy of the 0014 naming convention. Later metadata changes must not
# alter the table this revision creates.
_HISTORICAL_NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
_historical_metadata = MetaData(naming_convention=_HISTORICAL_NAMING_CONVENTION)
_TZ = DateTime(timezone=True)

# Referenced tables already exist from 0001/0012/0013. They are declared only
# so the historical foreign keys resolve; SchemaGenerator creates just
# meter_installations.
Table("meters", _historical_metadata, Column("id", BigInteger, primary_key=True))
Table("apartments", _historical_metadata, Column("id", BigInteger, primary_key=True))
Table("users", _historical_metadata, Column("id", BigInteger, primary_key=True))

# Shape from sjv_db.metadata at revision 0014. Later administrative name and
# order columns belong to 0041. initial_value stays NOT NULL until 0037.
meter_installations_0014 = Table(
    "meter_installations",
    _historical_metadata,
    Column("id", BigInteger, Identity(always=False), primary_key=True),
    Column("meter_id", BigInteger, ForeignKey("meters.id"), nullable=False),
    Column("apartment_id", BigInteger, ForeignKey("apartments.id"), nullable=False),
    Column("location", Text),
    Column("installed_at", _TZ, nullable=False),
    Column("removed_at", _TZ),
    Column("initial_value", Numeric(18, 6), nullable=False),
    Column("final_value", Numeric(18, 6)),
    Column("reason", Text, nullable=False),
    Column("seal_number", Text),
    Column("created_by", BigInteger, ForeignKey("users.id")),
    CheckConstraint(
        "removed_at IS NULL OR removed_at > installed_at",
        name="removed_after_installed",
    ),
    ExcludeConstraint(
        ("meter_id", "="),
        (text("tstzrange(installed_at, removed_at, '[)')"), "&&"),
        using="gist",
        name="ex_meter_installations_meter_overlap",
    ),
)


def _execute_script(name: str) -> None:
    script = _HERE.joinpath(name).read_text(encoding="utf-8")
    for statement in sql_statements(script):
        op.execute(statement)


def upgrade() -> None:
    op.execute("SET ROLE sjv_owner")
    bind = op.get_bind()
    SchemaGenerator(bind.dialect, bind, checkfirst=True).traverse_single(
        meter_installations_0014
    )
    _execute_script("0014_post.sql")


def downgrade() -> None:
    raise RuntimeError(
        "This migration is forward-only. Restore the database from backup instead of downgrade."
    )
