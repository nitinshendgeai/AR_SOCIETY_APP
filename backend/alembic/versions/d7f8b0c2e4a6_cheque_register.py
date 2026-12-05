"""Cheque register

Revision ID: d7f8b0c2e4a6
Revises: c6e7a9b1d3f5
Create Date: 2026-12-05

cheque_books and cheques. Also registers the "cheque_register" screen for the admin and committee roles. Idempotent.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'd7f8b0c2e4a6'
down_revision = 'c6e7a9b1d3f5'
branch_labels = None
depends_on    = None

CODE, NAME = "cheque_register", "Cheque Register"
DESCRIPTION = "Cheque books, cheques issued and received, deposits, bounces and stale cheques"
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

    if 'cheque_books' not in tables:
        op.create_table(
            'cheque_books', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('account_id', 'accounts.id', 'SET NULL', True), _fk('created_by', 'users.id', 'SET NULL', True),
            sa.Column('bank_name', sa.String(100), nullable=False),
            sa.Column('account_label', sa.String(60), nullable=True),
            sa.Column('first_number', sa.Integer(), nullable=False),
            sa.Column('last_number', sa.Integer(), nullable=False),
            sa.Column('received_on', sa.Date(), nullable=True),
            sa.Column('status', sa.String(10), nullable=False, server_default='active'),
            sa.Column('notes', sa.String(300), nullable=True))
    _ix(bind, 'cheque_books', 'ix_cheque_books_society_id', ['society_id'])

    if 'cheques' not in tables:
        op.create_table(
            'cheques', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('cheque_book_id', 'cheque_books.id', 'SET NULL', True), _fk('flat_id', 'flats.id', 'SET NULL', True),
            _fk('voucher_id', 'vouchers.id', 'SET NULL', True), _fk('receipt_id', 'payment_receipts.id', 'SET NULL', True),
            _fk('created_by', 'users.id', 'SET NULL', True),
            sa.Column('direction', sa.String(10), nullable=False),
            sa.Column('cheque_number', sa.String(20), nullable=False),
            sa.Column('cheque_date', sa.Date(), nullable=False),
            sa.Column('bank_name', sa.String(100), nullable=False),
            sa.Column('party_name', sa.String(150), nullable=False),
            sa.Column('amount', sa.Numeric(14, 2), nullable=False),
            sa.Column('purpose', sa.String(200), nullable=True),
            sa.Column('status', sa.String(10), nullable=False, server_default='issued'),
            sa.Column('status_date', sa.Date(), nullable=True),
            sa.Column('deposited_on', sa.Date(), nullable=True),
            sa.Column('cleared_on', sa.Date(), nullable=True),
            sa.Column('status_note', sa.String(300), nullable=True),
            sa.Column('bounce_charge', sa.Numeric(14, 2), nullable=True))
    _ix(bind, 'cheques', 'ix_cheques_society_id', ['society_id'])
    _ix(bind, 'cheques', 'ix_cheques_cheque_book_id', ['cheque_book_id'])
    _ix(bind, 'cheques', 'ix_cheques_society_dir_status', ['society_id', 'direction', 'status'])

    _register_form(bind)


def _register_form(bind):
    """Register the "cheque_register" screen and grant it to the admin and committee roles (as rbac_seed does)."""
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
    op.execute("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = 'cheque_register')")
    op.execute("DELETE FROM forms WHERE code = 'cheque_register'")
    tables = set(sa.inspect(bind).get_table_names())
    for t in ('cheques', 'cheque_books'):
        if t in tables:
            op.drop_table(t)
