"""Credit notes: a credit to a flat against a billed charge, and what of it went to which bill.

Revision ID: b3c5d7e9f1a4
Revises: a2b4c6d8e0f1
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "b3c5d7e9f1a4"
down_revision = "a2b4c6d8e0f1"
branch_labels = None
depends_on = None


def _base():
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


def _fk(col, target, ondelete, nullable=False):
    return sa.Column(col, UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _ix(table, col):
    name = f"ix_{table}_{col}"
    if name not in {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}:
        op.create_index(name, table, [col])


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())   # a database built from the models already has them
    if "credit_notes" not in tables:
        op.create_table(
            "credit_notes", *_base(), _fk("society_id", "societies.id", "CASCADE"), _fk("flat_id", "flats.id", "CASCADE"),
            sa.Column("number", sa.String(20), nullable=False),
            sa.Column("head", sa.String(200), nullable=False),
            _fk("ledger_id", "accounts.id", "RESTRICT"),
            sa.Column("amount", sa.Numeric(12, 2), nullable=False),
            sa.Column("tax_amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("bill_reference", sa.String(60), nullable=True),
            sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
            _fk("created_by", "users.id", "SET NULL", True), _fk("decided_by", "users.id", "SET NULL", True),
            sa.Column("decided_at", sa.DateTime(), nullable=True),
            sa.Column("approved_on", sa.Date(), nullable=True),
            _fk("voucher_id", "vouchers.id", "SET NULL", True),
            _fk("closed_by", "users.id", "SET NULL", True),
            sa.Column("closed_at", sa.DateTime(), nullable=True),
            sa.Column("close_reason", sa.Text(), nullable=True),
            sa.UniqueConstraint("society_id", "number", name="uq_credit_notes_number"))
    for col in ("society_id", "flat_id", "status"):
        _ix("credit_notes", col)
    if "credit_note_adjustments" not in tables:
        op.create_table(
            "credit_note_adjustments", *_base(), _fk("society_id", "societies.id", "CASCADE"),
            _fk("note_id", "credit_notes.id", "CASCADE"), _fk("bill_id", "maintenance_bills.id", "CASCADE"),
            _fk("flat_id", "flats.id", "CASCADE"),
            sa.Column("amount", sa.Numeric(12, 2), nullable=False),
            sa.Column("adjusted_on", sa.Date(), nullable=False),
            sa.Column("reversed_at", sa.DateTime(), nullable=True),
            sa.Column("reversal_reason", sa.Text(), nullable=True))
    for col in ("society_id", "note_id", "bill_id", "flat_id"):
        _ix("credit_note_adjustments", col)


def downgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    for table in ("credit_note_adjustments", "credit_notes"):
        if table in tables:
            op.drop_table(table)
