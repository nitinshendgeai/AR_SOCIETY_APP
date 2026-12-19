"""Accounts Agent: durable notification outbox (jobs + per-recipient deliveries)

Revision ID: c6e8a0b2d4f3
Revises: b5d7f9a1c3e2
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = 'c6e8a0b2d4f3'
down_revision = 'b5d7f9a1c3e2'
branch_labels = None
depends_on = None

JOBS = 'accounts_agent_notification_jobs'
DELIVERIES = 'accounts_agent_notification_deliveries'


def _base():
    return [
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


def upgrade():
    bind = op.get_bind()
    have = set(sa.inspect(bind).get_table_names())
    if JOBS not in have:
        op.create_table(
            JOBS, *_base(),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('idempotency_key', sa.String(200), nullable=False),
            sa.Column('dedupe', sa.String(200), nullable=False),
            sa.Column('kind', sa.String(12), nullable=False, server_default='message'),
            sa.Column('category', sa.String(20), nullable=False),
            sa.Column('priority', sa.String(10), nullable=False),
            sa.Column('ntype', sa.String(12), nullable=False, server_default='alert'),
            sa.Column('title', sa.String(255), nullable=True),
            sa.Column('body', sa.Text(), nullable=True),
            sa.Column('action_url', sa.String(500), nullable=True),
            sa.Column('payload', sa.JSON(), nullable=True),
            sa.Column('exclude', sa.JSON(), nullable=True),
            sa.Column('skip', sa.JSON(), nullable=True),
            sa.Column('status', sa.String(12), nullable=False, server_default='pending'),
            sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('next_attempt_at', sa.DateTime(), nullable=False),
            sa.Column('locked_until', sa.DateTime(), nullable=True),
            sa.Column('locked_by', sa.String(60), nullable=True),
            sa.Column('last_error', sa.Text(), nullable=True),
            sa.Column('sent_at', sa.DateTime(), nullable=True),
            sa.Column('dead_at', sa.DateTime(), nullable=True),
            sa.Column('escalated_at', sa.DateTime(), nullable=True),
            sa.Column('requeue_count', sa.Integer(), nullable=False, server_default='0'),
            sa.UniqueConstraint('society_id', 'idempotency_key', name='uq_agent_notify_job_idem'),
        )
        op.create_index('ix_accounts_agent_notification_jobs_society_id', JOBS, ['society_id'])
        op.create_index('ix_agent_notify_jobs_claim', JOBS, ['status', 'next_attempt_at'])
        op.create_index('ix_agent_notify_jobs_society', JOBS, ['society_id', 'status'])
    if DELIVERIES not in have:
        op.create_table(
            DELIVERIES, *_base(),
            sa.Column('job_id', UUID(as_uuid=True), sa.ForeignKey(JOBS + '.id', ondelete='CASCADE'), nullable=False),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('user_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('stage', sa.String(12), nullable=False, server_default='primary'),
            sa.Column('route', sa.String(20), nullable=False),
            sa.Column('fallback_reason', sa.String(30), nullable=True),
            sa.Column('status', sa.String(10), nullable=False, server_default='pending'),
            sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('last_error', sa.Text(), nullable=True),
            sa.Column('notification_id', UUID(as_uuid=True), nullable=True),
            sa.Column('duplicate', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('delivered_at', sa.DateTime(), nullable=True),
            sa.UniqueConstraint('job_id', 'user_id', name='uq_agent_notify_delivery'),
        )
        op.create_index('ix_accounts_agent_notification_deliveries_job_id', DELIVERIES, ['job_id'])
        op.create_index('ix_accounts_agent_notification_deliveries_society_id', DELIVERIES, ['society_id'])


def downgrade():
    bind = op.get_bind()
    have = set(sa.inspect(bind).get_table_names())
    for t in (DELIVERIES, JOBS):
        if t in have:
            op.drop_table(t)
