"""Payroll: settings, staff advances, monthly runs, payslips and advance recovery lines

Revision ID: e2a3c5d7f9b1
Revises: d1f2b4c6e8a0
Create Date: 2026-12-05

payroll_settings (per society), staff_advances, payroll_runs (one per society per month), payslips and
payslip_advance_lines. Also registers the "payroll" screen for the admin and committee roles. Idempotent.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'e2a3c5d7f9b1'
down_revision = 'd1f2b4c6e8a0'
branch_labels = None
depends_on    = None

CODE, NAME = "payroll", "Payroll"
DESCRIPTION = "Monthly salary calculation, payslips, advances and the payment register"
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


def _money(name, nullable=False, default=True):
    return sa.Column(name, sa.Numeric(12, 2), nullable=nullable, server_default='0' if default and not nullable else None)


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if 'payroll_settings' not in tables:
        op.create_table(
            'payroll_settings', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            sa.Column('pf_wage_ceiling', sa.Numeric(12, 2), nullable=False),
            sa.Column('pf_cap_wages', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('pf_employer_pct', sa.Numeric(5, 2), nullable=False),
            sa.Column('esi_gross_ceiling', sa.Numeric(12, 2), nullable=False),
            sa.Column('esi_employer_pct', sa.Numeric(5, 2), nullable=False),
            sa.Column('overtime_multiplier', sa.Numeric(4, 2), nullable=False),
            _fk('updated_by', 'users.id', 'SET NULL', True))
    _ix(bind, 'payroll_settings', 'uq_payroll_settings_society', ['society_id'], unique=True)

    if 'staff_advances' not in tables:
        op.create_table(
            'staff_advances', *_base(), _fk('society_id', 'societies.id', 'CASCADE'), _fk('staff_id', 'staff.id', 'CASCADE'),
            sa.Column('amount', sa.Numeric(12, 2), nullable=False),
            sa.Column('given_on', sa.Date(), nullable=False),
            sa.Column('reason', sa.String(300), nullable=True),
            sa.Column('monthly_recovery', sa.Numeric(12, 2), nullable=False),
            _money('recovered'),
            sa.Column('status', sa.String(10), nullable=False, server_default='open'),
            sa.Column('closed_on', sa.Date(), nullable=True),
            sa.Column('close_note', sa.String(300), nullable=True),
            _fk('created_by', 'users.id', 'SET NULL', True))
    _ix(bind, 'staff_advances', 'ix_staff_advances_society_id', ['society_id'])
    _ix(bind, 'staff_advances', 'ix_staff_advances_staff_id', ['staff_id'])
    _ix(bind, 'staff_advances', 'ix_staff_advances_status', ['status'])

    if 'payroll_runs' not in tables:
        op.create_table(
            'payroll_runs', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            sa.Column('year', sa.Integer(), nullable=False),
            sa.Column('month', sa.Integer(), nullable=False),
            sa.Column('status', sa.String(10), nullable=False, server_default='draft'),
            sa.Column('finalized_on', sa.Date(), nullable=True),
            _fk('finalized_by', 'users.id', 'SET NULL', True),
            _fk('created_by', 'users.id', 'SET NULL', True))
    _ix(bind, 'payroll_runs', 'ix_payroll_runs_society_id', ['society_id'])
    _ix(bind, 'payroll_runs', 'ix_payroll_runs_status', ['status'])
    _ix(bind, 'payroll_runs', 'uq_payroll_run_month', ['society_id', 'year', 'month'], unique=True)

    if 'payslips' not in tables:
        op.create_table(
            'payslips', *_base(), _fk('run_id', 'payroll_runs.id', 'CASCADE'), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('staff_id', 'staff.id', 'CASCADE'),
            sa.Column('staff_name', sa.String(255), nullable=False),
            sa.Column('employee_code', sa.String(20), nullable=True),
            sa.Column('working_days', sa.Integer(), nullable=False),
            sa.Column('paid_days', sa.Numeric(6, 2), nullable=False),
            sa.Column('absent_days', sa.Numeric(6, 2), nullable=False, server_default='0'),
            sa.Column('overtime_hours', sa.Numeric(7, 2), nullable=False, server_default='0'),
            *[_money(c) for c in ('basic', 'hra', 'conveyance', 'medical', 'special', 'shift_allowance', 'overtime_pay',
                                  'bonus', 'gross', 'pf_employee', 'esi_employee', 'tds', 'advance_recovery',
                                  'other_deduction', 'total_deductions', 'net', 'pf_employer', 'esi_employer')],
            sa.Column('pf_applies', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('esi_applies', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('adjustment_note', sa.String(300), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.Column('paid_on', sa.Date(), nullable=True),
            sa.Column('pay_mode', sa.String(15), nullable=True),
            sa.Column('pay_reference', sa.String(120), nullable=True))
    _ix(bind, 'payslips', 'ix_payslips_run_id', ['run_id'])
    _ix(bind, 'payslips', 'ix_payslips_society_id', ['society_id'])
    _ix(bind, 'payslips', 'ix_payslips_staff_id', ['staff_id'])
    _ix(bind, 'payslips', 'uq_payslip_run_staff', ['run_id', 'staff_id'], unique=True)

    if 'payslip_advance_lines' not in tables:
        op.create_table(
            'payslip_advance_lines', *_base(), _fk('payslip_id', 'payslips.id', 'CASCADE'),
            _fk('advance_id', 'staff_advances.id', 'CASCADE'),
            sa.Column('amount', sa.Numeric(12, 2), nullable=False))
    _ix(bind, 'payslip_advance_lines', 'ix_payslip_advance_lines_payslip_id', ['payslip_id'])
    _ix(bind, 'payslip_advance_lines', 'ix_payslip_advance_lines_advance_id', ['advance_id'])
    _register_form(bind)


def _register_form(bind):
    """Register the "share_register" screen and grant it to the admin and committee roles (as rbac_seed does)."""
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
    op.execute("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = 'payroll')")
    op.execute("DELETE FROM forms WHERE code = 'payroll'")
    tables = set(sa.inspect(bind).get_table_names())
    for t in ('payslip_advance_lines', 'payslips', 'payroll_runs', 'staff_advances', 'payroll_settings'):
        if t in tables:
            op.drop_table(t)
