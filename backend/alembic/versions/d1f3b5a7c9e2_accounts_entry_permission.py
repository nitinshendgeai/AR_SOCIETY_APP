"""Accounts data-entry permission

Revision ID: d1f3b5a7c9e2
Revises: c9e5a1b3d7f4
Create Date: 2026-12-09

Adds the `accounts_entry` permission ("Accounts data entry"). It is granted to no role here: a society gives it to its own
"Accounts entry" role in the Permission Matrix. Idempotent and reversible.
"""
import uuid
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision      = 'd1f3b5a7c9e2'
down_revision = 'c9e5a1b3d7f4'
branch_labels = None
depends_on    = None

CODE = 'accounts_entry'
NAME = 'Accounts data entry'
DESCRIPTION = 'Enter vouchers and view the books; entries wait for the Treasurer to approve'


def upgrade():
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT id FROM permissions WHERE code = :c"), {"c": CODE}).first():
        return
    now = datetime.utcnow()
    bind.execute(sa.text("""
        INSERT INTO permissions (id, code, name, description, created_at, updated_at, is_active)
        VALUES (:id, :code, :name, :description, :now, :now, true)
    """), {"id": uuid.uuid4(), "code": CODE, "name": NAME, "description": DESCRIPTION, "now": now})


def downgrade():
    op.execute(sa.text("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = :c)")
               .bindparams(c=CODE))
    op.execute(sa.text("DELETE FROM permissions WHERE code = :c").bindparams(c=CODE))
