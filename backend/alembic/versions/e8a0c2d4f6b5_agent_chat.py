"""Accounts Agent: assistant conversations and messages

Adds two tables only. Nothing existing is altered. A conversation belongs to one society and one user; messages carry
the words, the model, token counts and the sources used.

Revision ID: e8a0c2d4f6b5
Revises: d7f9b1c3e5a4
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = 'e8a0c2d4f6b5'
down_revision = 'd7f9b1c3e5a4'
branch_labels = None
depends_on = None

CONV = 'accounts_agent_chat_conversations'
MSG = 'accounts_agent_chat_messages'


def _base():
    return [
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


def upgrade():
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if CONV not in have:
        op.create_table(
            CONV, *_base(),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('user_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('title', sa.String(120), nullable=False),
            sa.Column('status', sa.String(10), nullable=False, server_default='active'),
            sa.Column('message_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('last_message_at', sa.DateTime(), nullable=True),
        )
        op.create_index('ix_accounts_agent_chat_conversations_society_id', CONV, ['society_id'])
        op.create_index('ix_agent_chat_conv_owner', CONV, ['society_id', 'user_id', 'status', 'last_message_at'])
    if MSG not in have:
        op.create_table(
            MSG, *_base(),
            sa.Column('conversation_id', UUID(as_uuid=True), sa.ForeignKey(f'{CONV}.id', ondelete='CASCADE'), nullable=False),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('user_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('role', sa.String(10), nullable=False),
            sa.Column('content', sa.Text(), nullable=False),
            sa.Column('status', sa.String(10), nullable=False, server_default='ok'),
            sa.Column('request_id', sa.String(64), nullable=True),
            sa.Column('model', sa.String(60), nullable=True),
            sa.Column('input_tokens', sa.Integer(), nullable=True),
            sa.Column('output_tokens', sa.Integer(), nullable=True),
            sa.Column('sources', sa.JSON(), nullable=True),
            sa.Column('access', sa.String(20), nullable=False, server_default='manager_above'),
            sa.UniqueConstraint('conversation_id', 'request_id', 'role', name='uq_agent_chat_request'),
        )
        op.create_index('ix_accounts_agent_chat_messages_society_id', MSG, ['society_id'])
        op.create_index('ix_agent_chat_msg_conv', MSG, ['conversation_id', 'created_at'])


def downgrade():
    have = set(sa.inspect(op.get_bind()).get_table_names())
    for t in (MSG, CONV):
        if t in have:
            op.drop_table(t)
