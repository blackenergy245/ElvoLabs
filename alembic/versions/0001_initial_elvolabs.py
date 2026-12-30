"""Initial ElvoLabs unified schema migration.

Revision ID: 0001_initial_elvolabs
Revises:
Create Date: 2026-12-21
"""
from alembic import op
from elvolabs.database import Base
from elvolabs import models  # noqa: F401

revision = "0001_initial_elvolabs"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
