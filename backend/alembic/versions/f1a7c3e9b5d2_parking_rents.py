"""Rented parking register

Revision ID: f1a7c3e9b5d2
Revises: e9c4f6a1b3d5
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f1a7c3e9b5d2"
down_revision = "e9c4f6a1b3d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("parking_rents"):
        return
    uuid = postgresql.UUID(as_uuid=True)
    op.create_table(
        "parking_rents",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("society_id", uuid, sa.ForeignKey("societies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_flat_id", uuid, sa.ForeignKey("flats.id", ondelete="CASCADE"), nullable=False),
        sa.Column("renter_flat_id", uuid, sa.ForeignKey("flats.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_name", sa.String(200)),
        sa.Column("renter_name", sa.String(200)),
        sa.Column("parking_number", sa.String(30)),
        sa.Column("monthly_rent", sa.Numeric(10, 2), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date()),
        sa.Column("notes", sa.Text()),
        sa.Column("created_by", uuid, sa.ForeignKey("users.id", ondelete="SET NULL")),
    )
    for column in ("society_id", "owner_flat_id", "renter_flat_id"):
        op.create_index(f"ix_parking_rents_{column}", "parking_rents", [column])


def downgrade() -> None:
    op.drop_table("parking_rents")
