"""Accounts Agent: approved Markdown knowledge base (index documents, chunks, events)

Adds three tables only; the Legal Library tables and rows are untouched. `document_type` is a plain string, so the
new knowledge document types need no schema change.

Revision ID: d7f9b1c3e5a4
Revises: c6e8a0b2d4f3
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = 'd7f9b1c3e5a4'
down_revision = 'c6e8a0b2d4f3'
branch_labels = None
depends_on = None

DOCS = 'accounts_agent_knowledge_documents'
CHUNKS = 'accounts_agent_knowledge_chunks'
EVENTS = 'accounts_agent_knowledge_events'
LEGAL = 'accounts_agent_legal_documents'


def _base():
    return [
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


def upgrade():
    have = set(sa.inspect(op.get_bind()).get_table_names())
    if DOCS not in have:
        op.create_table(
            DOCS, *_base(),
            sa.Column('document_id', UUID(as_uuid=True), sa.ForeignKey(f'{LEGAL}.id', ondelete='CASCADE'), nullable=False),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=True),
            sa.Column('jurisdiction', sa.String(20), nullable=False, server_default='IN-MH'),
            sa.Column('category', sa.String(30), nullable=False),
            sa.Column('doc_version', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('replaces_document_id', UUID(as_uuid=True), sa.ForeignKey(f'{LEGAL}.id', ondelete='SET NULL'),
                      nullable=True),
            sa.Column('content_hash', sa.String(64), nullable=False),
            sa.Column('indexer_version', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('state', sa.String(12), nullable=False, server_default='active'),
            sa.Column('chunk_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('quarantined_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('indexed_at', sa.DateTime(), nullable=True),
            sa.Column('retired_at', sa.DateTime(), nullable=True),
            sa.Column('retired_reason', sa.String(200), nullable=True),
            sa.Column('indexed_by', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
            sa.UniqueConstraint('document_id', name='uq_agent_knowledge_document'),
        )
        op.create_index('ix_accounts_agent_knowledge_documents_society_id', DOCS, ['society_id'])
        op.create_index('ix_agent_knowledge_docs_scope', DOCS, ['society_id', 'category', 'state'])
    if CHUNKS not in have:
        op.create_table(
            CHUNKS, *_base(),
            sa.Column('document_id', UUID(as_uuid=True), sa.ForeignKey(f'{LEGAL}.id', ondelete='CASCADE'), nullable=False),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=True),
            sa.Column('jurisdiction', sa.String(20), nullable=False, server_default='IN-MH'),
            sa.Column('category', sa.String(30), nullable=False),
            sa.Column('doc_version', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('ordinal', sa.Integer(), nullable=False),
            sa.Column('chunk_hash', sa.String(64), nullable=False),
            sa.Column('heading', sa.String(300), nullable=True),
            sa.Column('heading_path', sa.JSON(), nullable=True),
            sa.Column('clause_ref', sa.String(60), nullable=True),
            sa.Column('start_line', sa.Integer(), nullable=True),
            sa.Column('end_line', sa.Integer(), nullable=True),
            sa.Column('text', sa.Text(), nullable=False),
            sa.Column('suspicious', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.true()),
        )
        op.create_index('ix_accounts_agent_knowledge_chunks_society_id', CHUNKS, ['society_id'])
        op.create_index('ix_agent_knowledge_chunks_scope', CHUNKS, ['society_id', 'category', 'active'])
        op.create_index('ix_agent_knowledge_chunks_doc', CHUNKS, ['document_id', 'active'])
    if EVENTS not in have:
        op.create_table(
            EVENTS, *_base(),
            sa.Column('document_id', UUID(as_uuid=True), nullable=True),
            sa.Column('society_id', UUID(as_uuid=True), nullable=True),
            sa.Column('actor_id', UUID(as_uuid=True), nullable=True),
            sa.Column('action', sa.String(40), nullable=False),
            sa.Column('details', sa.JSON(), nullable=True),
        )
        op.create_index('ix_accounts_agent_knowledge_events_society_id', EVENTS, ['society_id'])
        op.create_index('ix_agent_knowledge_events_doc', EVENTS, ['document_id', 'created_at'])


def downgrade():
    have = set(sa.inspect(op.get_bind()).get_table_names())
    for t in (EVENTS, CHUNKS, DOCS):
        if t in have:
            op.drop_table(t)
