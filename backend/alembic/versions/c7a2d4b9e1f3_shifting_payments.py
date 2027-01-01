"""Shifting charges: payments and receipts

Additive: the shifting_payments table and a `reopened` flag on shifting_requests, whose "one open request" index now
leaves out a request reopened by a cancelled receipt. No existing row is changed.

Revision ID: c7a2d4b9e1f3
Revises: b6f1c3a8d2e4
Create Date: 2027-01-01
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "c7a2d4b9e1f3"
down_revision = "b6f1c3a8d2e4"
branch_labels = None
depends_on = None

_INDEX = "uq_shifting_open_per_flat_type"
_OPEN = "status IN ('submitted','approved') AND NOT reopened"
_OPEN_BEFORE = "status IN ('submitted','approved')"


def _fk(name, target, ondelete, nullable=False):
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _indexes(table):
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _open_index(where):
    if _INDEX in _indexes("shifting_requests"):
        op.drop_index(_INDEX, table_name="shifting_requests")
    op.create_index(_INDEX, "shifting_requests", ["flat_id", "shifting_type"], unique=True,
                    postgresql_where=sa.text(where), sqlite_where=sa.text(where))


def upgrade():
    # An earlier migration builds tables from the current models, so each piece may already be there.
    inspector = sa.inspect(op.get_bind())
    if "reopened" not in {c["name"] for c in inspector.get_columns("shifting_requests")}:
        op.add_column("shifting_requests", sa.Column("reopened", sa.Boolean(), nullable=False, server_default=sa.false()))
    _open_index(_OPEN)

    if "shifting_payments" not in set(inspector.get_table_names()):
        op.create_table(
            "shifting_payments",
            sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            _fk("society_id", "societies.id", "CASCADE"), _fk("request_id", "shifting_requests.id", "RESTRICT"),
            _fk("flat_id", "flats.id", "RESTRICT"),
            sa.Column("receipt_number", sa.String(50), nullable=False),
            sa.Column("payment_date", sa.Date(), nullable=False),
            sa.Column("amount", sa.Numeric(12, 2), nullable=False),
            sa.Column("tax_amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
            sa.Column("mode", sa.String(20), nullable=False),
            sa.Column("transaction_ref", sa.String(100)), sa.Column("bank_name", sa.String(100)),
            _fk("cash_bank_account_id", "accounts.id", "RESTRICT"),
            sa.Column("remarks", sa.Text()),
            _fk("received_by", "users.id", "SET NULL", True),
            sa.Column("cancelled_at", sa.DateTime()), _fk("cancelled_by", "users.id", "SET NULL", True),
            sa.Column("cancel_reason", sa.Text()),
            sa.UniqueConstraint("society_id", "receipt_number", name="uq_shifting_receipt_number"))
    have = _indexes("shifting_payments")
    for col in ("society_id", "request_id", "flat_id", "payment_date"):
        if f"ix_shifting_payments_{col}" not in have:
            op.create_index(f"ix_shifting_payments_{col}", "shifting_payments", [col])
    if "uq_shifting_live_payment" not in have:
        op.create_index("uq_shifting_live_payment", "shifting_payments", ["request_id"], unique=True,
                        postgresql_where=sa.text("cancelled_at IS NULL"), sqlite_where=sa.text("cancelled_at IS NULL"))


def downgrade():
    if "shifting_payments" in set(sa.inspect(op.get_bind()).get_table_names()):
        op.drop_table("shifting_payments")
    _open_index(_OPEN_BEFORE)
    if "reopened" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("shifting_requests")}:
        with op.batch_alter_table("shifting_requests") as batch:
            batch.drop_column("reopened")
