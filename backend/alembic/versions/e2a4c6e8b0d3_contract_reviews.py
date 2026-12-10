"""Accounts Agent: contract and document reviews

Revision ID: e2a4c6e8b0d3
Revises: e3a5c7d9b1f4
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = 'e2a4c6e8b0d3'
down_revision = 'e3a5c7d9b1f4'
branch_labels = None
depends_on = None

TABLE = 'accounts_agent_contract_reviews'


def upgrade():
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        op.create_table(
            TABLE,
            sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('created_by', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
            sa.Column('title', sa.String(300), nullable=False),
            sa.Column('contract_kind', sa.String(20), nullable=True),
            sa.Column('file_name', sa.String(300), nullable=False),
            sa.Column('mime_type', sa.String(100), nullable=True),
            sa.Column('size_bytes', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('sha256', sa.String(64), nullable=False),
            sa.Column('data', sa.LargeBinary(), nullable=True),
            sa.Column('page_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('extraction_quality', sa.String(20), nullable=True),
            sa.Column('extraction_issues', sa.JSON(), nullable=True),
            sa.Column('language', sa.String(20), nullable=True),
            sa.Column('pages', sa.JSON(), nullable=True),
            sa.Column('findings', sa.JSON(), nullable=True),
            sa.Column('summary', sa.JSON(), nullable=True),
            sa.Column('ai_used', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('ai_note', sa.String(400), nullable=True),
        )
    existing = {i['name'] for i in sa.inspect(bind).get_indexes(TABLE)}
    if 'ix_agent_contract_reviews_scope' not in existing:
        op.create_index('ix_agent_contract_reviews_scope', TABLE, ['society_id', 'created_at'])
    if 'ix_accounts_agent_contract_reviews_society_id' not in existing:
        op.create_index('ix_accounts_agent_contract_reviews_society_id', TABLE, ['society_id'])


def downgrade():
    bind = op.get_bind()
    if TABLE in sa.inspect(bind).get_table_names():
        op.drop_table(TABLE)
