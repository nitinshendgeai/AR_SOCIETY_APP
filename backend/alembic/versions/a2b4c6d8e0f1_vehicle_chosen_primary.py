"""Vehicles: remember which one a flat chose as its primary two-wheeler / four-wheeler.

Revision ID: a2b4c6d8e0f1
Revises: f1a7c3e9b5d2
"""
from alembic import op
import sqlalchemy as sa

revision = "a2b4c6d8e0f1"
down_revision = "f1a7c3e9b5d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "chosen_primary" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("vehicles")}:
        return                          # a database built from the current models already has it
    op.add_column("vehicles", sa.Column("chosen_primary", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("vehicles", "chosen_primary")
