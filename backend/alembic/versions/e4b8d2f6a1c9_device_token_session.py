"""Remember which sign-in registered each push token.

So that signing a device out (from "Signed-in devices", a password change or a reset) also stops its push alerts.
Additive: one nullable column, no data changed.

Revision ID: e4b8d2f6a1c9
Revises: f2a4c6e8b0d1
Create Date: 2026-12-31
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "e4b8d2f6a1c9"
down_revision = "f2a4c6e8b0d1"
branch_labels = None
depends_on = None


def _has_column():
    return "session_id" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("device_tokens")}


def upgrade():
    # An earlier migration builds tables from the current models, so the column may already be there.
    if not _has_column():
        op.add_column("device_tokens", sa.Column("session_id", UUID(as_uuid=True), nullable=True))


def downgrade():
    if _has_column():
        op.drop_column("device_tokens", "session_id")
