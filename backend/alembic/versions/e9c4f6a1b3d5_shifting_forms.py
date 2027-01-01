"""The shifting screens: forms "shifting" (office) and "my_shifting" (residents)

Additive: two forms and their default grants to the shared standard roles. Idempotent.

Revision ID: e9c4f6a1b3d5
Revises: d8b3e5c0a2f4
Create Date: 2027-01-01
"""
import json
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "e9c4f6a1b3d5"
down_revision = "d8b3e5c0a2f4"
branch_labels = None
depends_on = None

_OFFICE = ("Society Admin", "Committee Chairman", "Committee Secretary", "Committee Treasurer", "Committee Member",
           "Manager")
FORMS = (
    ("shifting", "Shifting Charges", "Move-in and move-out requests, collection, register and settings", _OFFICE),
    ("my_shifting", "My Shifting", "An owner's shifting requests and receipts", ("Resident",)),
)


def upgrade():
    bind = op.get_bind()
    now = datetime.utcnow()
    events = {}                                  # role id -> the one event its new grants point at
    for code, name, description, roles in FORMS:
        row = bind.execute(sa.text("SELECT id FROM forms WHERE code = :c"), {"c": code}).first()
        form_id = row[0] if row else uuid.uuid4()
        if not row:
            bind.execute(sa.text(
                "INSERT INTO forms (id, code, name, description, created_at, updated_at, is_active) "
                "VALUES (:id, :code, :name, :description, :now, :now, true)"),
                {"id": form_id, "code": code, "name": name, "description": description, "now": now})
        wanted = bind.execute(sa.text(
            "SELECT r.id FROM roles r WHERE r.name IN :names AND r.society_id IS NULL AND NOT EXISTS "
            "(SELECT 1 FROM role_forms x WHERE x.role_id = r.id AND x.form_id = :fid)"
        ).bindparams(sa.bindparam("names", expanding=True)), {"names": list(roles), "fid": form_id}).fetchall()
        for (role_id,) in wanted:
            if role_id not in events:
                events[role_id] = uuid.uuid4()
                bind.execute(sa.text(
                    "INSERT INTO grant_events (id, event_type, role_id, context, created_at, updated_at, is_active) "
                    "VALUES (:id, 'role_default', :rid, :context, :now, :now, true)"),
                    {"id": events[role_id], "rid": role_id, "context": json.dumps({"migration": revision}), "now": now})
            bind.execute(sa.text(
                "INSERT INTO role_forms (id, role_id, form_id, originating_grant_event_id, created_at, updated_at, "
                "is_active) VALUES (:id, :rid, :fid, :eid, :now, :now, true)"),
                {"id": uuid.uuid4(), "rid": role_id, "fid": form_id, "eid": events[role_id], "now": now})


def downgrade():
    bind = op.get_bind()
    for code, *_ in FORMS:
        # the grant events stay: the ledger of why grants existed is append-only
        bind.execute(sa.text("DELETE FROM role_forms WHERE form_id IN (SELECT id FROM forms WHERE code = :c)"),
                     {"c": code})
        bind.execute(sa.text("DELETE FROM forms WHERE code = :c"), {"c": code})
