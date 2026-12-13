"""Daily checklists by role

Revision ID: c5e7a9b1d3f6
Revises: b4d6f8a0c2e4
Create Date: 2026-12-12

Two tables: which roles a daily checklist is for, and the lines each person has ticked on a given day. Idempotent.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'c5e7a9b1d3f6'
down_revision = 'b4d6f8a0c2e4'
branch_labels = None
depends_on    = None


def _base(*cols):
    return [
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        *cols,
    ]


def upgrade():
    bind = op.get_bind()
    have = set(sa.inspect(bind).get_table_names())
    if 'checklist_template_roles' not in have:
        op.create_table(
            'checklist_template_roles',
            *_base(
                sa.Column('template_id', UUID(as_uuid=True), sa.ForeignKey('checklist_templates.id', ondelete='CASCADE'), nullable=False),
                sa.Column('role_id', UUID(as_uuid=True), sa.ForeignKey('roles.id', ondelete='CASCADE'), nullable=False),
                sa.UniqueConstraint('template_id', 'role_id', name='uq_checklist_template_role'),
            ))
        op.create_index('ix_checklist_template_roles_template_id', 'checklist_template_roles', ['template_id'])
        op.create_index('ix_checklist_template_roles_role_id', 'checklist_template_roles', ['role_id'])
    if 'daily_checklist_ticks' not in have:
        op.create_table(
            'daily_checklist_ticks',
            *_base(
                sa.Column('item_id', UUID(as_uuid=True), sa.ForeignKey('checklist_template_items.id', ondelete='CASCADE'), nullable=False),
                sa.Column('user_id', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
                sa.Column('for_date', sa.Date(), nullable=False),
                sa.Column('ticked_at', sa.DateTime(), nullable=False),
                sa.Column('note', sa.Text(), nullable=True),
                sa.UniqueConstraint('item_id', 'user_id', 'for_date', name='uq_daily_tick_item_user_date'),
            ))
        op.create_index('ix_daily_checklist_ticks_item_id', 'daily_checklist_ticks', ['item_id'])
        op.create_index('ix_daily_checklist_ticks_user_id', 'daily_checklist_ticks', ['user_id'])
        op.create_index('ix_daily_checklist_ticks_for_date', 'daily_checklist_ticks', ['for_date'])


def downgrade():
    op.drop_table('daily_checklist_ticks')
    op.drop_table('checklist_template_roles')
