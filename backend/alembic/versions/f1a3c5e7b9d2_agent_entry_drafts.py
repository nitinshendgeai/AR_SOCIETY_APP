"""Accounts Agent: the working kept for each drafted entry

Revision ID: f1a3c5e7b9d2
Revises: 543684aef60c
Create Date: 2026-12-21

* accounts_agent_entry_drafts: what the agent read, recommended and warned about for a voucher it drafted, shown to the
  approver. Additive, idempotent and reversible; it holds no accounting figures the books depend on.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'f1a3c5e7b9d2'
down_revision = '543684aef60c'
branch_labels = None
depends_on    = None


def upgrade():
    insp = sa.inspect(op.get_bind())
    if 'accounts_agent_entry_drafts' in set(insp.get_table_names()):
        return
    op.create_table(
        'accounts_agent_entry_drafts',
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('voucher_id', UUID(as_uuid=True), sa.ForeignKey('vouchers.id', ondelete='CASCADE'), nullable=False, unique=True),
        sa.Column('created_by', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('original_text', sa.Text(), nullable=True),
        sa.Column('reading', sa.JSON(), nullable=True),
        sa.Column('read_by', sa.String(20), nullable=True),
        sa.Column('suggestion', sa.JSON(), nullable=True),
        sa.Column('skill', sa.JSON(), nullable=True),
        sa.Column('warnings', sa.JSON(), nullable=True),
        sa.Column('edits', sa.JSON(), nullable=True),
        sa.Column('lines', sa.JSON(), nullable=True),
        sa.Column('balance', sa.JSON(), nullable=True),
    )


def downgrade():
    insp = sa.inspect(op.get_bind())
    if 'accounts_agent_entry_drafts' in set(insp.get_table_names()):
        op.drop_table('accounts_agent_entry_drafts')
