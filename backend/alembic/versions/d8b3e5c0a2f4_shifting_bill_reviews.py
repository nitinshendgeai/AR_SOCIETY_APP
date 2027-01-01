"""Shifting charges already on maintenance bills: which line belongs to which request

Additive: the shifting_bill_reviews table. No bill, voucher or other existing row is changed.

Revision ID: d8b3e5c0a2f4
Revises: c7a2d4b9e1f3
Create Date: 2027-01-01
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "d8b3e5c0a2f4"
down_revision = "c7a2d4b9e1f3"
branch_labels = None
depends_on = None

_TABLE = "shifting_bill_reviews"
_LINKED = "decision = 'linked'"


def _fk(name, target, ondelete, nullable=False):
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade():
    # An earlier migration builds tables from the current models, so the table may already be there.
    if _TABLE not in set(sa.inspect(op.get_bind()).get_table_names()):
        op.create_table(
            _TABLE,
            sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            _fk("society_id", "societies.id", "CASCADE"), _fk("request_id", "shifting_requests.id", "CASCADE"),
            _fk("line_item_id", "invoice_line_items.id", "CASCADE", True),
            _fk("flat_charge_id", "flat_charges.id", "CASCADE", True),
            sa.Column("decision", sa.String(10), nullable=False),
            sa.Column("charge_paid", sa.Boolean()), sa.Column("note", sa.Text()),
            _fk("decided_by", "users.id", "SET NULL", True))
    have = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(_TABLE)}
    for col in ("society_id", "request_id", "line_item_id", "flat_charge_id"):
        if f"ix_{_TABLE}_{col}" not in have:
            op.create_index(f"ix_{_TABLE}_{col}", _TABLE, [col])
    for name, col in (("uq_shifting_linked_line", "line_item_id"), ("uq_shifting_linked_request", "request_id")):
        if name not in have:
            op.create_index(name, _TABLE, [col], unique=True, postgresql_where=sa.text(_LINKED),
                            sqlite_where=sa.text(_LINKED))


def downgrade():
    if _TABLE in set(sa.inspect(op.get_bind()).get_table_names()):
        op.drop_table(_TABLE)
