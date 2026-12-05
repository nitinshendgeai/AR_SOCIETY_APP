"""Structural audit tracker: audits and the repairs they call for

Revision ID: f3b4d6e8a0c2
Revises: e2a3c5d7f9b1
Create Date: 2026-12-05

structural_audits and structural_audit_actions. Also registers the "structural_audit" screen for the admin and
committee roles. Idempotent.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'f3b4d6e8a0c2'
down_revision = 'e2a3c5d7f9b1'
branch_labels = None
depends_on    = None

CODE, NAME = "structural_audit", "Structural Audit"
DESCRIPTION = "Structural audits, their category and the repairs they call for"
_ROLES = ("Society Admin", "Committee Chairman", "Committee Secretary", "Committee Treasurer", "Committee Member")


def _base():
    return [
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


def _fk(col, target, ondelete, nullable=False):
    return sa.Column(col, UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _ix(bind, table, name, cols, **kw):
    if name not in {i['name'] for i in sa.inspect(bind).get_indexes(table)}:
        op.create_index(name, table, cols, **kw)


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if 'structural_audits' not in tables:
        op.create_table(
            'structural_audits', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            sa.Column('scope', sa.String(120), nullable=False),
            sa.Column('status', sa.String(12), nullable=False, server_default='scheduled'),
            sa.Column('scheduled_for', sa.Date(), nullable=True),
            sa.Column('auditor_name', sa.String(200), nullable=True),
            sa.Column('auditor_registration', sa.String(80), nullable=True),
            sa.Column('audited_on', sa.Date(), nullable=True),
            sa.Column('report_reference', sa.String(120), nullable=True),
            sa.Column('category', sa.String(4), nullable=True),
            sa.Column('cycle_years', sa.Integer(), nullable=False, server_default='3'),
            sa.Column('next_due_on', sa.Date(), nullable=True),
            sa.Column('summary', sa.Text(), nullable=True),
            sa.Column('fee', sa.Numeric(14, 2), nullable=True),
            sa.Column('presented_on', sa.Date(), nullable=True),
            _fk('created_by', 'users.id', 'SET NULL', True))
    _ix(bind, 'structural_audits', 'ix_structural_audits_society_id', ['society_id'])
    _ix(bind, 'structural_audits', 'ix_structural_audits_society_status', ['society_id', 'status'])

    if 'structural_audit_actions' not in tables:
        op.create_table(
            'structural_audit_actions', *_base(), _fk('audit_id', 'structural_audits.id', 'CASCADE'),
            _fk('society_id', 'societies.id', 'CASCADE'),
            sa.Column('description', sa.String(300), nullable=False),
            sa.Column('location', sa.String(120), nullable=True),
            sa.Column('priority', sa.String(10), nullable=False, server_default='medium'),
            sa.Column('estimated_cost', sa.Numeric(14, 2), nullable=True),
            sa.Column('actual_cost', sa.Numeric(14, 2), nullable=True),
            sa.Column('due_on', sa.Date(), nullable=True),
            sa.Column('status', sa.String(12), nullable=False, server_default='open'),
            sa.Column('done_on', sa.Date(), nullable=True),
            sa.Column('note', sa.String(300), nullable=True))
    _ix(bind, 'structural_audit_actions', 'ix_structural_audit_actions_audit_id', ['audit_id'])
    _ix(bind, 'structural_audit_actions', 'ix_structural_audit_actions_society_id', ['society_id'])

    _register_form(bind)


def _register_form(bind):
    """Register the "structural_audit" screen and grant it to the admin and committee roles (as rbac_seed does)."""
    now = datetime.utcnow()
    row = bind.execute(sa.text("SELECT id FROM forms WHERE code = :c"), {"c": CODE}).first()
    if row:
        form_id = row[0]
    else:
        form_id = uuid.uuid4()
        bind.execute(sa.text("""
            INSERT INTO forms (id, code, name, description, created_at, updated_at, is_active)
            VALUES (:id, :code, :name, :description, :now, :now, true)
        """), {"id": form_id, "code": CODE, "name": NAME, "description": DESCRIPTION, "now": now})
    missing = bind.execute(sa.text("""
        SELECT r.id FROM roles r
        WHERE r.name = ANY(:names)
          AND NOT EXISTS (SELECT 1 FROM role_forms x WHERE x.role_id = r.id AND x.form_id = :form_id)
    """), {"names": list(_ROLES), "form_id": form_id}).fetchall()
    for (role_id,) in missing:
        bind.execute(sa.text("""
            INSERT INTO role_forms (id, role_id, form_id, created_at, updated_at, is_active)
            VALUES (:id, :role_id, :form_id, :now, :now, true)
        """), {"id": uuid.uuid4(), "role_id": role_id, "form_id": form_id, "now": now})


def downgrade():
    bind = op.get_bind()
    op.execute("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = 'structural_audit')")
    op.execute("DELETE FROM forms WHERE code = 'structural_audit'")
    tables = set(sa.inspect(bind).get_table_names())
    for t in ('structural_audit_actions', 'structural_audits'):
        if t in tables:
            op.drop_table(t)
