"""Fixed deposit register

Revision ID: c6e7a9b1d3f5
Revises: b5d6f8a0c2e4
Create Date: 2026-12-05

fixed_deposits and fd_interest. Also registers the "fd_register" screen for the admin and committee roles. Idempotent.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'c6e7a9b1d3f5'
down_revision = 'b5d6f8a0c2e4'
branch_labels = None
depends_on    = None

CODE, NAME = "fd_register", "FD Register"
DESCRIPTION = "Fixed deposits held, their interest, tax deducted and maturity dates"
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

    if 'fixed_deposits' not in tables:
        op.create_table(
            'fixed_deposits', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('account_id', 'accounts.id', 'SET NULL', True), _fk('created_by', 'users.id', 'SET NULL', True),
            _fk('renewed_from_id', 'fixed_deposits.id', 'SET NULL', True), _fk('renewed_to_id', 'fixed_deposits.id', 'SET NULL', True),
            sa.Column('bank_name', sa.String(100), nullable=False),
            sa.Column('branch', sa.String(100), nullable=True),
            sa.Column('fd_number', sa.String(60), nullable=False),
            sa.Column('purpose', sa.String(100), nullable=True),
            sa.Column('principal', sa.Numeric(14, 2), nullable=False),
            sa.Column('rate_pct', sa.Numeric(5, 2), nullable=False),
            sa.Column('interest_payout', sa.String(12), nullable=False, server_default='cumulative'),
            sa.Column('compounding', sa.String(12), nullable=False, server_default='quarterly'),
            sa.Column('start_date', sa.Date(), nullable=False),
            sa.Column('maturity_date', sa.Date(), nullable=False),
            sa.Column('maturity_value', sa.Numeric(14, 2), nullable=False),
            sa.Column('maturity_from_bank', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('auto_renew', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('lien_note', sa.String(200), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.Column('status', sa.String(10), nullable=False, server_default='active'),
            sa.Column('closed_on', sa.Date(), nullable=True),
            sa.Column('amount_received', sa.Numeric(14, 2), nullable=True),
            sa.Column('close_reason', sa.String(300), nullable=True))
    _ix(bind, 'fixed_deposits', 'ix_fixed_deposits_society_id', ['society_id'])
    _ix(bind, 'fixed_deposits', 'ix_fixed_deposits_society_status', ['society_id', 'status'])

    if 'fd_interest' not in tables:
        op.create_table(
            'fd_interest', *_base(), _fk('fd_id', 'fixed_deposits.id', 'CASCADE'),
            sa.Column('received_on', sa.Date(), nullable=False),
            sa.Column('amount', sa.Numeric(14, 2), nullable=False),
            sa.Column('tds', sa.Numeric(14, 2), nullable=False, server_default='0'),
            sa.Column('note', sa.String(200), nullable=True))
    _ix(bind, 'fd_interest', 'ix_fd_interest_fd_id', ['fd_id'])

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
    op.execute("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = 'fd_register')")
    op.execute("DELETE FROM forms WHERE code = 'fd_register'")
    tables = set(sa.inspect(bind).get_table_names())
    for t in ('fd_interest', 'fixed_deposits'):
        if t in tables:
            op.drop_table(t)
