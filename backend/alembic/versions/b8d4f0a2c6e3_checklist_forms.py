"""Checklist forms: floor-wise and common-area checklists filled in by staff

Revision ID: b8d4f0a2c6e3
Revises: a7c3e9d1b5f2
Create Date: 2026-12-07

Adds how a checklist template is used (scope: duty | floor | common; existing templates stay "duty") and the tables that
keep each submission of a floor-wise or common-area form. Additive and idempotent: nothing existing is altered or dropped.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'b8d4f0a2c6e3'
down_revision = 'a7c3e9d1b5f2'
branch_labels = None
depends_on    = None


def _base():
    return [
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


def _fk(col, target, ondelete, nullable=False):
    return sa.Column(col, UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if 'scope' not in {c['name'] for c in insp.get_columns('checklist_templates')}:
        op.add_column('checklist_templates', sa.Column('scope', sa.String(10), nullable=False, server_default='duty'))
    tables = set(insp.get_table_names())
    if 'checklist_submissions' not in tables:
        op.create_table(
            'checklist_submissions', *_base(),
            _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('template_id', 'checklist_templates.id', 'SET NULL', True),
            sa.Column('template_name', sa.String(255), nullable=False),
            sa.Column('scope', sa.String(10), nullable=False),
            _fk('wing_id', 'wings.id', 'SET NULL', True),
            sa.Column('wing_name', sa.String(100), nullable=True),
            sa.Column('floor_number', sa.Integer(), nullable=True),
            _fk('area_id', 'common_areas.id', 'SET NULL', True),
            sa.Column('area_name', sa.String(100), nullable=True),
            _fk('submitted_by', 'users.id', 'SET NULL', True),
            sa.Column('submitted_at', sa.DateTime(), nullable=False),
            sa.Column('note', sa.Text(), nullable=True),
            sa.Column('issue_count', sa.Integer(), nullable=False, server_default='0'),
        )
        op.create_index('ix_checklist_submissions_society_id', 'checklist_submissions', ['society_id'])
        op.create_index('ix_checklist_submissions_template_id', 'checklist_submissions', ['template_id'])
        op.create_index('ix_checklist_submissions_submitted_by', 'checklist_submissions', ['submitted_by'])
        op.create_index('ix_checklist_submissions_submitted_at', 'checklist_submissions', ['submitted_at'])
        op.create_index('ix_checklist_submissions_target', 'checklist_submissions',
                        ['template_id', 'wing_id', 'floor_number', 'area_id'])
    if 'checklist_submission_items' not in tables:
        op.create_table(
            'checklist_submission_items', *_base(),
            _fk('submission_id', 'checklist_submissions.id', 'CASCADE'),
            _fk('template_item_id', 'checklist_template_items.id', 'SET NULL', True),
            sa.Column('sequence', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('title', sa.String(255), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('is_required', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('result', sa.String(6), nullable=False),
            sa.Column('note', sa.Text(), nullable=True),
        )
        op.create_index('ix_checklist_submission_items_submission_id', 'checklist_submission_items', ['submission_id'])


def downgrade() -> None:
    op.drop_table('checklist_submission_items')
    op.drop_table('checklist_submissions')
    op.drop_column('checklist_templates', 'scope')
