"""Accounts Agent: worker heartbeat

Revision ID: f3b5d7a9c1e4
Revises: d6f8b0c2e4a7
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = 'f3b5d7a9c1e4'
down_revision = 'd6f8b0c2e4a7'
branch_labels = None
depends_on = None

TABLE = 'accounts_agent_worker_heartbeats'


def upgrade():
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        op.create_table(
            TABLE,
            sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('worker_id', sa.String(120), nullable=False),
            sa.Column('last_seen_at', sa.DateTime(), nullable=False),
            sa.UniqueConstraint('worker_id', name='uq_agent_worker_heartbeat_worker'),
        )


def downgrade():
    bind = op.get_bind()
    if TABLE in sa.inspect(bind).get_table_names():
        op.drop_table(TABLE)
