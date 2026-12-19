"""An administrator's word on possible duplicate entries

Revision ID: a1d7c3e9b5f2
Revises: e7a9c1d3f5b8
Create Date: 2026-12-19

Adds one new table; no existing row is changed. Idempotent.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'a1d7c3e9b5f2'
down_revision = 'e7a9c1d3f5b8'
branch_labels = None
depends_on    = None


def upgrade():
    if 'duplicate_marks' in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        'duplicate_marks',
        sa.Column('id', UUID(as_uuid=True), primary_key=True),
        sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
        sa.Column('entity_type', sa.String(20), nullable=False),
        sa.Column('entity_id', UUID(as_uuid=True), nullable=False),
        sa.Column('kind', sa.String(16), nullable=False),
        sa.Column('duplicate_of_id', UUID(as_uuid=True), nullable=True),
        sa.Column('reason', sa.Text, nullable=True),
        sa.Column('marked_by', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column('is_active', sa.Boolean, nullable=False, server_default=sa.true()),
        sa.UniqueConstraint('society_id', 'entity_type', 'entity_id', name='uq_duplicate_mark_entity'),
    )
    op.create_index('ix_duplicate_marks_society_id', 'duplicate_marks', ['society_id'])
    op.create_index('ix_duplicate_marks_society', 'duplicate_marks', ['society_id', 'entity_type'])


def downgrade():
    op.drop_table('duplicate_marks')
