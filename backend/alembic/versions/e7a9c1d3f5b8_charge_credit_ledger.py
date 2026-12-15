"""Keep which ledger a charge is credited to, and what billed each bill line

Revision ID: e7a9c1d3f5b8
Revises: f3b5d7a9c1e4
Create Date: 2026-12-13

Adds nullable columns only; no existing row is changed or backfilled. Bills, vouchers and closed years stay as they are.
Idempotent.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'e7a9c1d3f5b8'
down_revision = 'f3b5d7a9c1e4'
branch_labels = None
depends_on    = None

# (table, column, referenced table or None, constraint name or None, index name or None)
COLUMNS = [
    ('maintenance_elements', 'is_fund_contribution', None, None, None),
    ('invoice_line_items', 'credit_ledger_id', 'accounts', 'fk_invoice_line_items_credit_ledger', None),
    ('invoice_line_items', 'charge_config_id', 'maintenance_charge_configs', 'fk_invoice_line_items_charge_config',
     'ix_invoice_line_items_charge_config_id'),
    ('invoice_line_items', 'flat_charge_id', 'flat_charges', 'fk_invoice_line_items_flat_charge',
     'ix_invoice_line_items_flat_charge_id'),
    ('flat_charges', 'credit_ledger_id', 'accounts', 'fk_flat_charges_credit_ledger', None),
    ('levy_plans', 'credit_ledger_id', 'accounts', 'fk_levy_plans_credit_ledger', None),
    ('maintenance_charge_configs', 'credit_ledger_id', 'accounts', 'fk_maintenance_charge_configs_credit_ledger', None),
]


def _has(table, column):
    return column in {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    for table, column, target, fk, index in COLUMNS:
        if _has(table, column):
            continue
        if target is None:
            op.add_column(table, sa.Column(column, sa.Boolean(), nullable=True))
            continue
        op.add_column(table, sa.Column(column, UUID(as_uuid=True), nullable=True))
        if op.get_bind().dialect.name != 'sqlite':      # SQLite cannot add a constraint to an existing table
            op.create_foreign_key(fk, table, target, [column], ['id'], ondelete='SET NULL')
        if index:
            op.create_index(index, table, [column])


def downgrade():
    for table, column, _target, _fk, index in reversed(COLUMNS):
        if not _has(table, column):
            continue
        if index:
            op.drop_index(index, table_name=table)
        op.drop_column(table, column)           # PostgreSQL drops the column's foreign key with it
