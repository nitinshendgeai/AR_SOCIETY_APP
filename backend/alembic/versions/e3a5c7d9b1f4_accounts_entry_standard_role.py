"""The standard "Accounts Entry" role

Revision ID: e3a5c7d9b1f4
Revises: d1f3b5a7c9e2
Create Date: 2026-12-10

Creates the standard (platform-wide) role "Accounts Entry", shared by every society, and grants it what a new society's copy
gets from app.core.rbac_seed: the permissions `accounts_entry` and `any_member`, and the screens Accounts, Vendor Bills,
Bank Reconciliation, Cheque Register and FD Register plus the screens every member has. A society's own custom role of the
same name is left alone. Idempotent and reversible.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision      = 'e3a5c7d9b1f4'
down_revision = 'd1f3b5a7c9e2'
branch_labels = None
depends_on    = None

ROLE = "Accounts Entry"
DESCRIPTION = "Enters vouchers and the cheque and FD registers; the Committee Treasurer approves what they enter"
PERMISSIONS = ("accounts_entry", "any_member")
FORMS = (
    "accounts", "vendor_bills", "bank_reconciliation", "cheque_register", "fd_register",      # the accounts screens
    "meetings", "polls", "documents", "certificates", "parcels", "domestic_help", "visitors",   # what every member has
    "complaints", "notices", "amenities",
)


def upgrade():
    bind = op.get_bind()
    now = datetime.utcnow()
    row = bind.execute(sa.text("SELECT id FROM roles WHERE name = :n AND society_id IS NULL"), {"n": ROLE}).first()
    if row:
        role_id = row[0]
    else:
        role_id = uuid.uuid4()
        bind.execute(sa.text("""
            INSERT INTO roles (id, name, description, society_id, created_at, updated_at, is_active)
            VALUES (:id, :name, :description, NULL, :now, :now, true)
        """), {"id": role_id, "name": ROLE, "description": DESCRIPTION, "now": now})

    for code in PERMISSIONS:
        perm = bind.execute(sa.text("SELECT id FROM permissions WHERE code = :c"), {"c": code}).first()
        if not perm:
            continue
        has = bind.execute(sa.text("SELECT 1 FROM role_permissions WHERE role_id = :r AND permission_id = :p"),
                           {"r": role_id, "p": perm[0]}).first()
        if not has:
            bind.execute(sa.text("""
                INSERT INTO role_permissions (id, role_id, permission_id, created_at, updated_at, is_active)
                VALUES (:id, :r, :p, :now, :now, true)
            """), {"id": uuid.uuid4(), "r": role_id, "p": perm[0], "now": now})

    for code in FORMS:
        form = bind.execute(sa.text("SELECT id FROM forms WHERE code = :c"), {"c": code}).first()
        if not form:
            continue
        has = bind.execute(sa.text("SELECT 1 FROM role_forms WHERE role_id = :r AND form_id = :f"),
                           {"r": role_id, "f": form[0]}).first()
        if not has:
            bind.execute(sa.text("""
                INSERT INTO role_forms (id, role_id, form_id, created_at, updated_at, is_active)
                VALUES (:id, :r, :f, :now, :now, true)
            """), {"id": uuid.uuid4(), "r": role_id, "f": form[0], "now": now})


def downgrade():
    bind = op.get_bind()
    row = bind.execute(sa.text("SELECT id FROM roles WHERE name = :n AND society_id IS NULL"), {"n": ROLE}).first()
    if not row:
        return
    role_id = row[0]
    in_use = bind.execute(sa.text("SELECT 1 FROM user_roles WHERE role_id = :r"), {"r": role_id}).first()
    if in_use:
        return                      # somebody holds it: keep the role and what it grants rather than strip them
    bind.execute(sa.text("DELETE FROM role_permissions WHERE role_id = :r"), {"r": role_id})
    bind.execute(sa.text("DELETE FROM role_forms WHERE role_id = :r"), {"r": role_id})
    bind.execute(sa.text("DELETE FROM roles WHERE id = :r"), {"r": role_id})
