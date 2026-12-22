"""Accounts Agent assistant: per-conversation usage counters and in-flight token reservations

Adds columns only (nothing is dropped or rewritten). Conversations get running totals (input and output tokens, questions,
local and AI-assisted answers) so the per-conversation limits are enforced from one row; messages get the tokens held back
for a question that is being answered, so simultaneous questions cannot spend the same remaining allowance.

Bye-law answers, entry reading and contract review hold their share of the allowance in a table of reservations, one row
per request with its own id and status (settled or released once, by that id only). The usage table gets a count of requests
whose token use the provider did not report and a count of requests that were held but never submitted.

Revision ID: b9e1c3a5d7f0
Revises: 543684aef60c
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'b9e1c3a5d7f0'
down_revision = '543684aef60c'
branch_labels = None
depends_on = None

CONV = 'accounts_agent_chat_conversations'
MSG = 'accounts_agent_chat_messages'
USAGE = 'accounts_agent_ai_usage'
USAGE_COLUMNS = (('unknown_usage_calls', sa.Integer(), False, '0'), ('unsent_calls', sa.Integer(), False, '0'))
RES = 'accounts_agent_ai_reservations'
COUNTERS = ('input_tokens', 'output_tokens', 'question_count', 'local_answers', 'ai_answers')


def _columns(table):
    return {c['name'] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if CONV in have:
        cols = _columns(CONV)
        for name in COUNTERS:
            if name not in cols:
                op.add_column(CONV, sa.Column(name, sa.Integer(), nullable=False, server_default='0'))
    if USAGE in have:
        cols = _columns(USAGE)
        for name, typ, nullable, default in USAGE_COLUMNS:
            if name not in cols:
                op.add_column(USAGE, sa.Column(name, typ, nullable=nullable, server_default=default))
    if RES not in have and 'societies' in have:
        op.create_table(
            RES,
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column('society_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('feature', sa.String(30), nullable=False),
            sa.Column('tokens', sa.Integer(), nullable=False),
            sa.Column('status', sa.String(10), nullable=False, server_default='held'),
            sa.Column('expires_at', sa.DateTime(), nullable=False),
            sa.Column('settled_at', sa.DateTime(), nullable=True),
            sa.Column('input_tokens', sa.Integer(), nullable=True),
            sa.Column('output_tokens', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index('ix_accounts_agent_ai_reservations_society_id', RES, ['society_id'])
        op.create_index('ix_agent_ai_reservation_live', RES, ['society_id', 'status', 'expires_at'])
    if MSG in have:
        cols = _columns(MSG)
        if 'reserved_tokens' not in cols:
            op.add_column(MSG, sa.Column('reserved_tokens', sa.Integer(), nullable=True))
        if 'reserved_until' not in cols:
            op.add_column(MSG, sa.Column('reserved_until', sa.DateTime(), nullable=True))


def downgrade():
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if RES in have:
        op.drop_table(RES)
    if USAGE in have:
        cols = _columns(USAGE)
        for name, *_ in reversed(USAGE_COLUMNS):
            if name in cols:
                op.drop_column(USAGE, name)
    if MSG in have:
        cols = _columns(MSG)
        for name in ('reserved_until', 'reserved_tokens'):
            if name in cols:
                op.drop_column(MSG, name)
    if CONV in have:
        cols = _columns(CONV)
        for name in reversed(COUNTERS):
            if name in cols:
                op.drop_column(CONV, name)
