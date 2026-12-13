"""Checklists can be given to named people

Revision ID: d6f8b0c2e4a7
Revises: c5e7a9b1d3f6
Create Date: 2026-12-13

A checklist (floor-wise form, common-area form or daily checklist) can be given to roles (checklist_template_roles) and
now also to named people. Idempotent.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'd6f8b0c2e4a7'
down_revision = 'c5e7a9b1d3f6'
branch_labels = None
depends_on    = None


def upgrade():
    bind = op.get_bind()
    if 'checklist_template_users' in sa.inspect(bind).get_table_names():
        return
    op.create_table(
        'checklist_template_users',
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('template_id', UUID(as_uuid=True), sa.ForeignKey('checklist_templates.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.UniqueConstraint('template_id', 'user_id', name='uq_checklist_template_user'),
    )
    op.create_index('ix_checklist_template_users_template_id', 'checklist_template_users', ['template_id'])
    op.create_index('ix_checklist_template_users_user_id', 'checklist_template_users', ['user_id'])


def downgrade():
    op.drop_table('checklist_template_users')
