"""Share register: share certificates and nominees

Revision ID: b8d0f2a4c6e9
Revises: a7c9e1b3d5f8
Create Date: 2026-12-05

share_certificates: the certificates a society issues to members (one active number per society).
share_nominees: the nominees a member names for the shares of a flat.
Also registers the "share_register" screen and grants it to the admin and committee roles. Idempotent.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision      = 'b8d0f2a4c6e9'
down_revision = 'a7c9e1b3d5f8'
branch_labels = None
depends_on    = None

CODE, NAME = "share_register", "Share Register"
DESCRIPTION = "Share certificates, the share ledger and members' nominees"
_ROLES = ("Society Admin", "Committee Chairman", "Committee Secretary", "Committee Treasurer", "Committee Member")


def _base():
    return [
        sa.Column('id', UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
    ]


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if 'share_certificates' not in tables:
        op.create_table(
            'share_certificates', *_base(),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('flat_id', UUID(as_uuid=True), sa.ForeignKey('flats.id', ondelete='RESTRICT'), nullable=False),
            sa.Column('holder_name', sa.String(255), nullable=False),
            sa.Column('certificate_number', sa.String(30), nullable=False),
            sa.Column('share_count', sa.Integer(), nullable=False),
            sa.Column('face_value', sa.Numeric(10, 2), nullable=False),
            sa.Column('distinctive_from', sa.Integer(), nullable=True),
            sa.Column('distinctive_to', sa.Integer(), nullable=True),
            sa.Column('issue_date', sa.Date(), nullable=False),
            sa.Column('status', sa.String(15), nullable=False, server_default='issued'),
            sa.Column('ended_on', sa.Date(), nullable=True),
            sa.Column('ended_reason', sa.Text(), nullable=True),
            sa.Column('replaced_by_id', UUID(as_uuid=True), sa.ForeignKey('share_certificates.id', ondelete='SET NULL'), nullable=True),
            sa.Column('remarks', sa.Text(), nullable=True),
            sa.Column('created_by', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        )
    have = {i['name'] for i in sa.inspect(bind).get_indexes('share_certificates')}
    for name, col in (('ix_share_certificates_society_id', 'society_id'), ('ix_share_certificates_flat_id', 'flat_id'),
                      ('ix_share_certificates_status', 'status')):
        if name not in have:
            op.create_index(name, 'share_certificates', [col])
    if 'uq_share_cert_society_number' not in have:
        op.create_index('uq_share_cert_society_number', 'share_certificates', ['society_id', 'certificate_number'],
                        unique=True, postgresql_where=sa.text("status = 'issued'"))

    if 'share_nominees' not in tables:
        op.create_table(
            'share_nominees', *_base(),
            sa.Column('society_id', UUID(as_uuid=True), sa.ForeignKey('societies.id', ondelete='CASCADE'), nullable=False),
            sa.Column('flat_id', UUID(as_uuid=True), sa.ForeignKey('flats.id', ondelete='RESTRICT'), nullable=False),
            sa.Column('member_name', sa.String(255), nullable=False),
            sa.Column('nominee_name', sa.String(255), nullable=False),
            sa.Column('relationship_to_member', sa.String(60), nullable=True),
            sa.Column('share_percent', sa.Numeric(5, 2), nullable=False),
            sa.Column('date_of_birth', sa.Date(), nullable=True),
            sa.Column('guardian_name', sa.String(255), nullable=True),
            sa.Column('phone', sa.String(20), nullable=True),
            sa.Column('address', sa.Text(), nullable=True),
            sa.Column('nomination_date', sa.Date(), nullable=False),
            sa.Column('remarks', sa.Text(), nullable=True),
            sa.Column('created_by', UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        )
    have = {i['name'] for i in sa.inspect(bind).get_indexes('share_nominees')}
    for name, col in (('ix_share_nominees_society_id', 'society_id'), ('ix_share_nominees_flat_id', 'flat_id')):
        if name not in have:
            op.create_index(name, 'share_nominees', [col])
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
    op.execute("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = 'share_register')")
    op.execute("DELETE FROM forms WHERE code = 'share_register'")
    tables = set(sa.inspect(bind).get_table_names())
    if 'share_nominees' in tables:
        op.drop_table('share_nominees')
    if 'share_certificates' in tables:
        op.drop_table('share_certificates')
