"""Special levy plans: what to raise, each flat's share, exemptions

Revision ID: a4c5e7f9b1d3
Revises: f3b4d6e8a0c2
Create Date: 2026-12-05

levy_plans, levy_exemptions and levy_shares. Also registers the "special_levy" screen for the admin and
committee roles. Idempotent.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'a4c5e7f9b1d3'
down_revision = 'f3b4d6e8a0c2'
branch_labels = None
depends_on    = None

CODE, NAME = "special_levy", "Special Levy"
DESCRIPTION = "Work out a special levy for major repairs and share it over the flats"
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

    if 'levy_plans' not in tables:
        op.create_table(
            'levy_plans', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            sa.Column('title', sa.String(200), nullable=False),
            sa.Column('purpose', sa.Text(), nullable=True),
            _fk('audit_id', 'structural_audits.id', 'SET NULL', True),
            sa.Column('works_cost', sa.Numeric(14, 2), nullable=False),
            sa.Column('other_cost', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('contingency_pct', sa.Numeric(5, 2), nullable=False, server_default='0'),
            sa.Column('professional_pct', sa.Numeric(5, 2), nullable=False, server_default='0'),
            sa.Column('fund_available', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('basis', sa.String(8), nullable=False, server_default='equal'),
            sa.Column('instalment_count', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('first_due_on', sa.Date(), nullable=False),
            sa.Column('status', sa.String(10), nullable=False, server_default='draft'),
            sa.Column('approved_on', sa.Date(), nullable=True),
            sa.Column('approval_reference', sa.String(200), nullable=True),
            sa.Column('amount_to_collect', sa.Numeric(14, 2), nullable=True),
            sa.Column('cancel_reason', sa.String(300), nullable=True),
            _fk('created_by', 'users.id', 'SET NULL', True))
    _ix(bind, 'levy_plans', 'ix_levy_plans_society_id', ['society_id'])
    _ix(bind, 'levy_plans', 'ix_levy_plans_society_status', ['society_id', 'status'])

    if 'levy_exemptions' not in tables:
        op.create_table(
            'levy_exemptions', *_base(), _fk('plan_id', 'levy_plans.id', 'CASCADE'), _fk('flat_id', 'flats.id', 'CASCADE'),
            sa.Column('reason', sa.String(300), nullable=False))
    _ix(bind, 'levy_exemptions', 'ix_levy_exemptions_plan_id', ['plan_id'])
    _ix(bind, 'levy_exemptions', 'uq_levy_exemption_plan_flat', ['plan_id', 'flat_id'], unique=True)

    if 'levy_shares' not in tables:
        op.create_table(
            'levy_shares', *_base(), _fk('plan_id', 'levy_plans.id', 'CASCADE'), _fk('flat_id', 'flats.id', 'CASCADE'),
            sa.Column('flat_label', sa.String(80), nullable=False),
            sa.Column('area_sqft', sa.Numeric(10, 2), nullable=True),
            sa.Column('amount', sa.Numeric(14, 2), nullable=False),
            sa.Column('exempt_reason', sa.String(300), nullable=True))
    _ix(bind, 'levy_shares', 'ix_levy_shares_plan_id', ['plan_id'])
    _ix(bind, 'levy_shares', 'uq_levy_share_plan_flat', ['plan_id', 'flat_id'], unique=True)

    _register_form(bind)


def _register_form(bind):
    """Register the "special_levy" screen and grant it to the admin and committee roles (as rbac_seed does)."""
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
    op.execute("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = 'special_levy')")
    op.execute("DELETE FROM forms WHERE code = 'special_levy'")
    tables = set(sa.inspect(bind).get_table_names())
    for t in ('levy_shares', 'levy_exemptions', 'levy_plans'):
        if t in tables:
            op.drop_table(t)
