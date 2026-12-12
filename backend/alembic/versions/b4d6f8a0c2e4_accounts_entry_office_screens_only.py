"""Accounts Entry is an office role: take away the flat-oriented screens

Revision ID: b4d6f8a0c2e4
Revises: e5c7e9a1b3d6
Create Date: 2026-12-12

The standard "Accounts Entry" role was given every member screen, including Visitors, Parcels, Daily help, Complaints,
Amenities, Polls and Certificates, which are about living in a flat. A person who is not a resident should not see them,
so they are removed from the standard role (a society's own custom role is left alone). Idempotent.
"""
import sqlalchemy as sa
from alembic import op

revision      = 'b4d6f8a0c2e4'
down_revision = 'e5c7e9a1b3d6'
branch_labels = None
depends_on    = None

ROLE = "Accounts Entry"
FLAT_FORMS = ("visitors", "parcels", "domestic_help", "complaints", "polls", "certificates", "amenities")


def upgrade():
    bind = op.get_bind()
    role = bind.execute(sa.text("SELECT id FROM roles WHERE name = :n AND society_id IS NULL"), {"n": ROLE}).first()
    if not role:
        return
    for code in FLAT_FORMS:
        bind.execute(sa.text(
            "DELETE FROM role_forms WHERE role_id = :r AND form_id IN (SELECT id FROM forms WHERE code = :c)"),
            {"r": role[0], "c": code})


def downgrade():
    pass                # the screens were wrong for the role; not put back
