"""Societies' own maintenance categories

Revision ID: e7c1a9d4b2f6
Revises: d2e4a6c8f0b3
Create Date: 2026-12-25

A new table, and an optional link from maintenance_elements. Existing rows are not touched. Idempotent.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'e7c1a9d4b2f6'
down_revision = 'd2e4a6c8f0b3'
branch_labels = None
depends_on    = None


def upgrade():
    bind = op.get_bind()
    if 'maintenance_categories' not in sa.inspect(bind).get_table_names():
        op.create_table(
            'maintenance_categories',
            sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('name', sa.String(100), nullable=False),
            sa.Column('behaves_like', sa.String(30), nullable=False),
            sa.UniqueConstraint('society_id', 'name', name='uq_maintenance_category_name'),
        )
    indexes = {i['name'] for i in sa.inspect(bind).get_indexes('maintenance_categories')}
    if 'ix_maintenance_categories_society_id' not in indexes:
        op.create_index('ix_maintenance_categories_society_id', 'maintenance_categories', ['society_id'])
    if 'category_id' not in {c['name'] for c in sa.inspect(bind).get_columns('maintenance_elements')}:
        with op.batch_alter_table('maintenance_elements') as batch:
            batch.add_column(sa.Column('category_id', UUID(as_uuid=True), nullable=True))
            batch.create_foreign_key('fk_maintenance_elements_category', 'maintenance_categories',
                                     ['category_id'], ['id'], ondelete='SET NULL')


def downgrade():
    bind = op.get_bind()
    if 'category_id' in {c['name'] for c in sa.inspect(bind).get_columns('maintenance_elements')}:
        with op.batch_alter_table('maintenance_elements') as batch:
            batch.drop_column('category_id')
    if 'maintenance_categories' in sa.inspect(bind).get_table_names():
        op.drop_table('maintenance_categories')
