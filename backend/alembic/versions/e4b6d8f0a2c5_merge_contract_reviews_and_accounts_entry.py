"""Merge the contract-reviews and accounts-entry-standard-role heads

Revision ID: e4b6d8f0a2c5
Revises: e2a4c6e8b0d3, e3a5c7d9b1f4

Both migrations branched from d1f3b5a7c9e2, leaving two Alembic heads so
`alembic upgrade head` failed on deploy. This merge has no schema changes.
"""

revision = 'e4b6d8f0a2c5'
down_revision = ('e2a4c6e8b0d3', 'e3a5c7d9b1f4')
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
