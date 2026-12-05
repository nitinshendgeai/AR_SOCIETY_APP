"""AGM and meeting operations: rules, issued notices, dispatch tracker, proxies, flat attendance

Revision ID: d1f2b4c6e8a0
Revises: c9e1a3b5d7f0
Create Date: 2026-12-05

meeting_rules (per society), meeting_notices, notice_dispatches, meeting_proxies, meeting_flat_attendance.
Also registers the "agm_manager" screen for the admin and committee roles. Idempotent.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'd1f2b4c6e8a0'
down_revision = 'c9e1a3b5d7f0'
branch_labels = None
depends_on    = None

CODE, NAME = "agm_manager", "AGM & Notices"
DESCRIPTION = "Meeting notices, dispatch tracking, proxies and quorum"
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

    if 'meeting_rules' not in tables:
        op.create_table(
            'meeting_rules', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            sa.Column('notice_days_general', sa.Integer(), nullable=False),
            sa.Column('notice_days_committee', sa.Integer(), nullable=False),
            sa.Column('quorum_percent', sa.Numeric(5, 2), nullable=False),
            sa.Column('quorum_minimum', sa.Integer(), nullable=False),
            sa.Column('adjourned_waives_quorum', sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column('max_proxies_per_holder', sa.Integer(), nullable=False),
            _fk('updated_by', 'users.id', 'SET NULL', True))
    _ix(bind, 'meeting_rules', 'uq_meeting_rules_society', ['society_id'], unique=True)

    if 'meeting_notices' not in tables:
        op.create_table(
            'meeting_notices', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('meeting_id', 'meetings.id', 'CASCADE'),
            sa.Column('notice_date', sa.Date(), nullable=False),
            sa.Column('revision', sa.Integer(), nullable=False, server_default='1'),
            sa.Column('body', sa.Text(), nullable=False),
            sa.Column('signed_by', sa.String(200), nullable=True),
            sa.Column('designation', sa.String(100), nullable=True),
            _fk('issued_by', 'users.id', 'SET NULL', True))
    _ix(bind, 'meeting_notices', 'ix_meeting_notices_society_id', ['society_id'])
    _ix(bind, 'meeting_notices', 'ix_meeting_notices_meeting_id', ['meeting_id'])

    if 'notice_dispatches' not in tables:
        op.create_table(
            'notice_dispatches', *_base(), _fk('notice_id', 'meeting_notices.id', 'CASCADE'),
            _fk('flat_id', 'flats.id', 'CASCADE'),
            sa.Column('mode', sa.String(15), nullable=False),
            sa.Column('dispatched_on', sa.Date(), nullable=False),
            sa.Column('acknowledged_on', sa.Date(), nullable=True),
            sa.Column('remarks', sa.String(300), nullable=True))
    _ix(bind, 'notice_dispatches', 'ix_notice_dispatches_notice_id', ['notice_id'])
    _ix(bind, 'notice_dispatches', 'ix_notice_dispatches_flat_id', ['flat_id'])
    _ix(bind, 'notice_dispatches', 'uq_notice_dispatch_flat', ['notice_id', 'flat_id'], unique=True)

    if 'meeting_proxies' not in tables:
        op.create_table(
            'meeting_proxies', *_base(), _fk('society_id', 'societies.id', 'CASCADE'),
            _fk('meeting_id', 'meetings.id', 'CASCADE'), _fk('flat_id', 'flats.id', 'CASCADE'),
            sa.Column('given_by', sa.String(200), nullable=False),
            sa.Column('holder_name', sa.String(200), nullable=False),
            _fk('holder_flat_id', 'flats.id', 'SET NULL', True),
            sa.Column('received_on', sa.Date(), nullable=False),
            sa.Column('revoked', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('revoked_on', sa.Date(), nullable=True),
            sa.Column('remarks', sa.String(300), nullable=True))
    _ix(bind, 'meeting_proxies', 'ix_meeting_proxies_society_id', ['society_id'])
    _ix(bind, 'meeting_proxies', 'ix_meeting_proxies_meeting_id', ['meeting_id'])
    _ix(bind, 'meeting_proxies', 'uq_meeting_proxy_flat', ['meeting_id', 'flat_id'], unique=True,
        postgresql_where=sa.text("revoked = false"), sqlite_where=sa.text("revoked = 0"))

    if 'meeting_flat_attendance' not in tables:
        op.create_table(
            'meeting_flat_attendance', *_base(), _fk('meeting_id', 'meetings.id', 'CASCADE'),
            _fk('flat_id', 'flats.id', 'CASCADE'),
            sa.Column('mode', sa.String(6), nullable=False),
            _fk('proxy_id', 'meeting_proxies.id', 'SET NULL', True))
    _ix(bind, 'meeting_flat_attendance', 'ix_meeting_flat_attendance_meeting_id', ['meeting_id'])
    _ix(bind, 'meeting_flat_attendance', 'uq_flat_attendance', ['meeting_id', 'flat_id'], unique=True)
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
    op.execute("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = 'agm_manager')")
    op.execute("DELETE FROM forms WHERE code = 'agm_manager'")
    tables = set(sa.inspect(bind).get_table_names())
    for t in ('meeting_flat_attendance', 'meeting_proxies', 'notice_dispatches', 'meeting_notices', 'meeting_rules'):
        if t in tables:
            op.drop_table(t)
