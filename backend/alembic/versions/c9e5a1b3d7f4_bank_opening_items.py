"""Bank opening uncleared items

Revision ID: c9e5a1b3d7f4
Revises: b8d4f0a2c6e3
Create Date: 2026-12-08

bank_opening_items: cheques issued and deposits made before a society's books started in the app that the bank had not
cleared by then, so the Bank Reconciliation Statement can add / take them off until the bank clears them.
bank_statement_entries.matched_opening_item_id: the opening item a statement row cleared. Additive and idempotent.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision      = 'c9e5a1b3d7f4'
down_revision = 'b8d4f0a2c6e3'
branch_labels = None
depends_on    = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if 'bank_opening_items' not in insp.get_table_names():
        op.create_table(
            'bank_opening_items',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('society_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('bank_account_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('accounts.id', ondelete='CASCADE'), nullable=False),
            sa.Column('item_date', sa.Date(), nullable=False),
            sa.Column('direction', sa.String(8), nullable=False),
            sa.Column('amount', sa.Numeric(14, 2), nullable=False),
            sa.Column('reference', sa.String(100), nullable=True),
            sa.Column('description', sa.String(300), nullable=True),
            sa.Column('cleared_date', sa.Date(), nullable=True),
            sa.Column('cleared_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
            sa.Column('created_by', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        )
        op.create_index('ix_bank_opening_items_society_id', 'bank_opening_items', ['society_id'])
        op.create_index('ix_bank_opening_items_bank_account_id', 'bank_opening_items', ['bank_account_id'])
        op.create_index('ix_bank_opening_items_cleared_date', 'bank_opening_items', ['cleared_date'])
    insp = sa.inspect(op.get_bind())
    if 'matched_opening_item_id' not in {c['name'] for c in insp.get_columns('bank_statement_entries')}:
        op.add_column('bank_statement_entries',
                      sa.Column('matched_opening_item_id', postgresql.UUID(as_uuid=True), nullable=True))
        op.create_foreign_key('fk_bank_statement_entries_opening_item', 'bank_statement_entries', 'bank_opening_items',
                              ['matched_opening_item_id'], ['id'], ondelete='SET NULL')
        op.create_index('ix_bank_statement_entries_matched_opening_item_id', 'bank_statement_entries',
                        ['matched_opening_item_id'])


def downgrade():
    op.drop_index('ix_bank_statement_entries_matched_opening_item_id', table_name='bank_statement_entries')
    op.drop_constraint('fk_bank_statement_entries_opening_item', 'bank_statement_entries', type_='foreignkey')
    op.drop_column('bank_statement_entries', 'matched_opening_item_id')
    op.drop_table('bank_opening_items')
