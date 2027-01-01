"""Shifting charges: settings, requests and their documents

Additive: three new tables, five permissions and their default grants to the standard roles. No existing row is
changed. A society's account group and ledgers are made only when it saves its shifting settings.

Revision ID: b6f1c3a8d2e4
Revises: e4b8d2f6a1c9
Create Date: 2027-01-01
"""
import json
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b6f1c3a8d2e4"
down_revision = "e4b8d2f6a1c9"
branch_labels = None
depends_on = None

_PLATFORM_SOCIETY = ("Platform Admin", "Society Admin")
_COMMITTEE = ("Committee Chairman", "Committee Secretary", "Committee Treasurer", "Committee Member")
_OFFICE = (*_PLATFORM_SOCIETY, *_COMMITTEE, "Manager")

PERMISSIONS = [
    ("shifting_view", "View shifting charges", "See the society's shifting requests and collections", _OFFICE),
    ("shifting_create", "Make shifting requests", "Make and withdraw shifting requests for any flat", _OFFICE),
    ("shifting_approve", "Approve shifting requests", "Approve or reject shifting requests made by others",
     (*_PLATFORM_SOCIETY, "Committee Chairman", "Committee Secretary", "Committee Treasurer")),
    ("shifting_collect", "Collect shifting charges", "Record the payment and issue the receipt",
     (*_PLATFORM_SOCIETY, "Committee Treasurer", "Manager")),
    ("shifting_cancel", "Cancel shifting receipts", "Cancel a shifting receipt and reverse its voucher",
     (*_PLATFORM_SOCIETY, *_COMMITTEE)),
]
_OPEN = "status IN ('submitted','approved')"


def _base():
    return [sa.Column("id", UUID(as_uuid=True), primary_key=True, nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true())]


def _fk(name, target, ondelete, nullable=False):
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target, ondelete=ondelete), nullable=nullable)


def _ix(table, name, cols, **kw):
    if name not in {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}:
        op.create_index(name, table, cols, **kw)


def upgrade():
    # An earlier migration builds tables from the current models, so each one may already be there.
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "shifting_settings" not in tables:
        op.create_table(
            "shifting_settings", *_base(), _fk("society_id", "societies.id", "CASCADE"),
            sa.Column("inward_amount", sa.Numeric(12, 2), nullable=False),
            sa.Column("outward_amount", sa.Numeric(12, 2), nullable=False),
            _fk("inward_ledger_id", "accounts.id", "RESTRICT"), _fk("outward_ledger_id", "accounts.id", "RESTRICT"),
            sa.Column("gst_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            _fk("updated_by", "users.id", "SET NULL", True))
    _ix("shifting_settings", "uq_shifting_settings_society", ["society_id"], unique=True)

    if "shifting_requests" not in tables:
        op.create_table(
            "shifting_requests", *_base(), _fk("society_id", "societies.id", "CASCADE"),
            _fk("flat_id", "flats.id", "RESTRICT"),
            sa.Column("request_number", sa.String(30), nullable=False),
            sa.Column("shifting_type", sa.String(10), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("expected_date", sa.Date(), nullable=False),
            _fk("owner_resident_id", "residents.id", "SET NULL", True),
            sa.Column("owner_name", sa.String(255), nullable=False),
            _fk("tenant_id", "tenants.id", "SET NULL", True),
            sa.Column("tenant_name", sa.String(255), nullable=False),
            sa.Column("contact_number", sa.String(20), nullable=False),
            sa.Column("remarks", sa.Text()),
            sa.Column("amount", sa.Numeric(12, 2), nullable=False),
            _fk("created_by", "users.id", "SET NULL", True), _fk("modified_by", "users.id", "SET NULL", True),
            _fk("decided_by", "users.id", "SET NULL", True),
            sa.Column("decided_at", sa.DateTime()), sa.Column("decision_note", sa.Text()),
            sa.UniqueConstraint("society_id", "request_number", name="uq_shifting_request_number"))
    for col in ("society_id", "flat_id", "status", "created_by"):
        _ix("shifting_requests", f"ix_shifting_requests_{col}", [col])
    _ix("shifting_requests", "uq_shifting_open_per_flat_type", ["flat_id", "shifting_type"], unique=True,
        postgresql_where=sa.text(_OPEN), sqlite_where=sa.text(_OPEN))

    if "shifting_documents" not in tables:
        op.create_table(
            "shifting_documents", *_base(), _fk("society_id", "societies.id", "CASCADE"),
            _fk("request_id", "shifting_requests.id", "CASCADE"),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("mime_type", sa.String(100), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("data", sa.LargeBinary(), nullable=False),
            _fk("uploaded_by", "users.id", "SET NULL", True))
    for col in ("society_id", "request_id"):
        _ix("shifting_documents", f"ix_shifting_documents_{col}", [col])

    _seed_permissions(op.get_bind())


def _seed_permissions(bind):
    """Add the permissions and grant them to the standard roles, as rbac_seed does for a role made later. Each grant
    points at a grant event, which says why it exists."""
    now = datetime.utcnow()
    events = {}                                  # role id -> the one event its new grants point at
    for code, name, description, roles in PERMISSIONS:
        row = bind.execute(sa.text("SELECT id FROM permissions WHERE code = :c"), {"c": code}).first()
        perm_id = row[0] if row else uuid.uuid4()
        if not row:
            bind.execute(sa.text(
                "INSERT INTO permissions (id, code, name, description, created_at, updated_at, is_active) "
                "VALUES (:id, :code, :name, :description, :now, :now, true)"),
                {"id": perm_id, "code": code, "name": name, "description": description, "now": now})
        wanted = bind.execute(sa.text(
            "SELECT r.id FROM roles r WHERE r.name IN :names AND r.society_id IS NULL AND NOT EXISTS "
            "(SELECT 1 FROM role_permissions x WHERE x.role_id = r.id AND x.permission_id = :pid)"
        ).bindparams(sa.bindparam("names", expanding=True)), {"names": list(roles), "pid": perm_id}).fetchall()
        for (role_id,) in wanted:
            if role_id not in events:
                events[role_id] = uuid.uuid4()
                bind.execute(sa.text(
                    "INSERT INTO grant_events (id, event_type, role_id, context, created_at, updated_at, is_active) "
                    "VALUES (:id, 'role_default', :rid, :context, :now, :now, true)"),
                    {"id": events[role_id], "rid": role_id, "context": json.dumps({"migration": revision}), "now": now})
            bind.execute(sa.text(
                "INSERT INTO role_permissions (id, role_id, permission_id, originating_grant_event_id, created_at, "
                "updated_at, is_active) VALUES (:id, :rid, :pid, :eid, :now, :now, true)"),
                {"id": uuid.uuid4(), "rid": role_id, "pid": perm_id, "eid": events[role_id], "now": now})


def downgrade():
    bind = op.get_bind()
    codes = [p[0] for p in PERMISSIONS]
    for code in codes:
        # the grant events stay: the ledger of why grants existed is append-only
        bind.execute(sa.text("UPDATE grant_events SET permission_id = NULL WHERE permission_id IN "
                             "(SELECT id FROM permissions WHERE code = :c)"), {"c": code})
        bind.execute(sa.text("DELETE FROM role_permissions WHERE permission_id IN "
                             "(SELECT id FROM permissions WHERE code = :c)"), {"c": code})
        bind.execute(sa.text("DELETE FROM permissions WHERE code = :c"), {"c": code})
    for table in ("shifting_documents", "shifting_requests", "shifting_settings"):
        if table in set(sa.inspect(bind).get_table_names()):
            op.drop_table(table)
