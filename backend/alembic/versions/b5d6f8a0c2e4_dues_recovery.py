"""Dues recovery: first/final notices and instalment payment plans

Revision ID: b5d6f8a0c2e4
Revises: a4c5e7f9b1d3
Create Date: 2026-12-05

dues_notices, dues_payment_plans, dues_payment_plan_bills and dues_payment_plan_instalments. Also registers the
"dues_recovery" screen for the admin and committee roles. Idempotent.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'b5d6f8a0c2e4'
down_revision = 'a4c5e7f9b1d3'
branch_labels = None
depends_on    = None

CODE, NAME = "dues_recovery", "Dues Recovery"
DESCRIPTION = "Send first and final dues notices and agree instalment plans with defaulting members"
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

    if 'dues_notices' not in tables:
        op.create_table(
            'dues_notices', *_base(), _fk('society_id', 'societies.id', 'CASCADE'), _fk('flat_id', 'flats.id', 'CASCADE'),
            _fk('issued_by', 'users.id', 'SET NULL', True),
            sa.Column('notice_number', sa.String(30), nullable=False),
            sa.Column('stage', sa.String(8), nullable=False),
            sa.Column('issued_on', sa.Date(), nullable=False),
            sa.Column('pay_by', sa.Date(), nullable=False),
            sa.Column('total_due', sa.Numeric(14, 2), nullable=False),
            sa.Column('bills_json', sa.Text(), nullable=False),
            sa.Column('flat_label', sa.String(80), nullable=False),
            sa.Column('member_name', sa.String(200), nullable=True),
            sa.Column('delivery_mode', sa.String(10), nullable=False, server_default='app'),
            sa.Column('notified', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('status', sa.String(10), nullable=False, server_default='issued'),
            sa.Column('withdraw_reason', sa.String(300), nullable=True))
    _ix(bind, 'dues_notices', 'ix_dues_notices_society_id', ['society_id'])
    _ix(bind, 'dues_notices', 'ix_dues_notices_flat_id', ['flat_id'])
    _ix(bind, 'dues_notices', 'ix_dues_notices_flat_stage', ['flat_id', 'stage'])

    if 'dues_payment_plans' not in tables:
        op.create_table(
            'dues_payment_plans', *_base(), _fk('society_id', 'societies.id', 'CASCADE'), _fk('flat_id', 'flats.id', 'CASCADE'),
            _fk('created_by', 'users.id', 'SET NULL', True), _fk('waiver_id', 'interest_waivers.id', 'SET NULL', True),
            sa.Column('plan_number', sa.String(30), nullable=False),
            sa.Column('flat_label', sa.String(80), nullable=False),
            sa.Column('member_name', sa.String(200), nullable=True),
            sa.Column('agreed_on', sa.Date(), nullable=False),
            sa.Column('approval_reference', sa.String(200), nullable=False),
            sa.Column('total_covered', sa.Numeric(14, 2), nullable=False),
            sa.Column('instalment_count', sa.Integer(), nullable=False),
            sa.Column('grace_days', sa.Integer(), nullable=False, server_default='7'),
            sa.Column('waive_interest', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('status', sa.String(10), nullable=False, server_default='active'),
            sa.Column('closed_on', sa.Date(), nullable=True),
            sa.Column('close_reason', sa.String(300), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True))
    _ix(bind, 'dues_payment_plans', 'ix_dues_payment_plans_society_id', ['society_id'])
    _ix(bind, 'dues_payment_plans', 'ix_dues_payment_plans_flat_id', ['flat_id'])
    _ix(bind, 'dues_payment_plans', 'ix_dues_plans_flat_status', ['flat_id', 'status'])

    if 'dues_payment_plan_bills' not in tables:
        op.create_table(
            'dues_payment_plan_bills', *_base(), _fk('plan_id', 'dues_payment_plans.id', 'CASCADE'),
            _fk('bill_id', 'maintenance_bills.id', 'SET NULL', True),
            sa.Column('invoice_number', sa.String(30), nullable=False),
            sa.Column('outstanding_at_agreement', sa.Numeric(14, 2), nullable=False))
    _ix(bind, 'dues_payment_plan_bills', 'ix_dues_payment_plan_bills_plan_id', ['plan_id'])
    _ix(bind, 'dues_payment_plan_bills', 'ix_dues_payment_plan_bills_bill_id', ['bill_id'])

    if 'dues_payment_plan_instalments' not in tables:
        op.create_table(
            'dues_payment_plan_instalments', *_base(), _fk('plan_id', 'dues_payment_plans.id', 'CASCADE'),
            sa.Column('no', sa.Integer(), nullable=False),
            sa.Column('due_on', sa.Date(), nullable=False),
            sa.Column('amount', sa.Numeric(14, 2), nullable=False))
    _ix(bind, 'dues_payment_plan_instalments', 'ix_dues_payment_plan_instalments_plan_id', ['plan_id'])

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
    op.execute("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = 'dues_recovery')")
    op.execute("DELETE FROM forms WHERE code = 'dues_recovery'")
    tables = set(sa.inspect(bind).get_table_names())
    for t in ('dues_payment_plan_instalments', 'dues_payment_plan_bills', 'dues_payment_plans', 'dues_notices'):
        if t in tables:
            op.drop_table(t)
