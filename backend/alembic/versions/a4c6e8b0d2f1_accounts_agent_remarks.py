"""Accounts Agent: append-only remarks

Revision ID: a4c6e8b0d2f1
Revises: e7a9c1d3f5b8
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = 'a4c6e8b0d2f1'
down_revision = 'e7a9c1d3f5b8'
branch_labels = None
depends_on = None

TABLE = 'accounts_agent_remarks'


def upgrade():
    bind = op.get_bind()
    if TABLE in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        TABLE,
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
        sa.Column('finding_id', UUID(as_uuid=True), sa.ForeignKey('accounts_agent_findings.id', ondelete='CASCADE'), nullable=True),
        sa.Column('proposal_id', UUID(as_uuid=True), sa.ForeignKey('accounts_agent_proposals.id', ondelete='CASCADE'), nullable=True),
        sa.Column('event_type', sa.String(40), nullable=False),
        sa.Column('source', sa.String(12), nullable=False),
        sa.Column('actor_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('details', sa.JSON(), nullable=True),
        sa.Column('generated_by', sa.String(20), nullable=False, server_default='deterministic'),
        sa.Column('dedupe_key', sa.String(160), nullable=False),
        sa.UniqueConstraint('society_id', 'dedupe_key', name='uq_agent_remark_event'),
    )
    op.create_index('ix_accounts_agent_remarks_society_id', TABLE, ['society_id'])
    op.create_index('ix_agent_remarks_finding', TABLE, ['society_id', 'finding_id', 'created_at'])
    op.create_index('ix_agent_remarks_proposal', TABLE, ['society_id', 'proposal_id', 'created_at'])


def downgrade():
    bind = op.get_bind()
    if TABLE in sa.inspect(bind).get_table_names():
        op.drop_table(TABLE)
