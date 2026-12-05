"""Transfers and NOC: applications, checklist, timeline and fee settings

Revision ID: c9e1a3b5d7f0
Revises: b8d0f2a4c6e9
Create Date: 2026-12-05

transfer_settings: per-society transfer fee, entrance fee, share fee and premium rules.
transfer_applications: one flat's transfer (sale/gift/inheritance/other) from application to completion;
only one open application per flat. transfer_checklist_items / transfer_events: documents and timeline.
Also registers the "transfers" screen for the admin and committee roles. Idempotent.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'c9e1a3b5d7f0'
down_revision = 'b8d0f2a4c6e9'
branch_labels = None
depends_on    = None

CODE, NAME = "transfers", "Transfers & NOC"
DESCRIPTION = "Flat transfer applications, NOCs and transfer fees"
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
    money = lambda n, p=12: sa.Column(n, sa.Numeric(p, 2), nullable=True)

    if 'transfer_settings' not in tables:
        op.create_table(
            'transfer_settings', *_base(),
            _fk('society_id', 'societies.id', 'CASCADE'),
            money('transfer_fee'), money('entrance_fee'), money('share_fee'),
            sa.Column('premium_percent', sa.Numeric(6, 3), nullable=True),
            money('premium_cap'), money('premium_minimum'),
            _fk('updated_by', 'users.id', 'SET NULL', True))
    _ix(bind, 'transfer_settings', 'uq_transfer_settings_society', ['society_id'], unique=True)

    if 'transfer_applications' not in tables:
        zero = lambda n, p=12: sa.Column(n, sa.Numeric(p, 2), nullable=False, server_default='0')
        op.create_table(
            'transfer_applications', *_base(),
            _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('flat_id', 'flats.id', 'RESTRICT'),
            sa.Column('application_number', sa.String(30), nullable=False),
            sa.Column('transfer_type', sa.String(15), nullable=False),
            sa.Column('status', sa.String(12), nullable=False, server_default='applied'),
            sa.Column('transferor_name', sa.String(255), nullable=False),
            sa.Column('transferee_name', sa.String(255), nullable=False),
            sa.Column('transferee_phone', sa.String(20), nullable=True),
            sa.Column('transferee_email', sa.String(255), nullable=True),
            sa.Column('heir_relationship', sa.String(60), nullable=True),
            money('consideration', 14),
            sa.Column('agreement_date', sa.Date(), nullable=True),
            sa.Column('applied_on', sa.Date(), nullable=False),
            zero('transfer_fee_amount'), zero('premium_amount'), zero('entrance_fee_amount'), zero('share_fee_amount'),
            sa.Column('fees_paid_on', sa.Date(), nullable=True),
            sa.Column('fees_reference', sa.String(120), nullable=True),
            zero('dues_at_application', 14),
            sa.Column('dues_override_reason', sa.Text(), nullable=True),
            sa.Column('approved_on', sa.Date(), nullable=True),
            sa.Column('approval_reference', sa.String(200), nullable=True),
            sa.Column('decision_note', sa.Text(), nullable=True),
            _fk('decided_by', 'users.id', 'SET NULL', True),
            _fk('noc_request_id', 'certificate_requests.id', 'SET NULL', True),
            sa.Column('noc_number', sa.String(40), nullable=True),
            sa.Column('no_dues_number', sa.String(40), nullable=True),
            sa.Column('completed_on', sa.Date(), nullable=True),
            _fk('share_certificate_id', 'share_certificates.id', 'SET NULL', True),
            sa.Column('remarks', sa.Text(), nullable=True),
            _fk('created_by', 'users.id', 'SET NULL', True))
    _ix(bind, 'transfer_applications', 'ix_transfer_applications_society_id', ['society_id'])
    _ix(bind, 'transfer_applications', 'ix_transfer_applications_flat_id', ['flat_id'])
    _ix(bind, 'transfer_applications', 'ix_transfer_applications_status', ['status'])
    _ix(bind, 'transfer_applications', 'uq_transfer_open_per_flat', ['flat_id'], unique=True,
        postgresql_where=sa.text("status IN ('applied','approved')"),
        sqlite_where=sa.text("status IN ('applied','approved')"))

    if 'transfer_checklist_items' not in tables:
        op.create_table(
            'transfer_checklist_items', *_base(),
            _fk('application_id', 'transfer_applications.id', 'CASCADE'),
            sa.Column('position', sa.Integer(), nullable=False),
            sa.Column('code', sa.String(40), nullable=False),
            sa.Column('label', sa.String(200), nullable=False),
            sa.Column('required', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('done', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('done_on', sa.Date(), nullable=True),
            sa.Column('note', sa.String(300), nullable=True))
    _ix(bind, 'transfer_checklist_items', 'ix_transfer_checklist_items_application_id', ['application_id'])

    if 'transfer_events' not in tables:
        op.create_table(
            'transfer_events', *_base(),
            _fk('application_id', 'transfer_applications.id', 'CASCADE'),
            sa.Column('event', sa.String(30), nullable=False),
            sa.Column('happened_on', sa.Date(), nullable=False),
            sa.Column('note', sa.String(500), nullable=True),
            _fk('by_user_id', 'users.id', 'SET NULL', True))
    _ix(bind, 'transfer_events', 'ix_transfer_events_application_id', ['application_id'])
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
    op.execute("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = 'transfers')")
    op.execute("DELETE FROM forms WHERE code = 'transfers'")
    tables = set(sa.inspect(bind).get_table_names())
    for t in ('transfer_events', 'transfer_checklist_items', 'transfer_applications', 'transfer_settings'):
        if t in tables:
            op.drop_table(t)
