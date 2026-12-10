"""No-op revision on top of the head merge

Revision ID: e5c7e9a1b3d6
Revises: e4b6d8f0a2c5

CI's reversibility check runs `alembic downgrade -1` from the head, which
is ambiguous when the head is itself a merge revision. Keeping a
single-parent revision on top of the merge keeps that check meaningful.
No schema changes.
"""

revision = 'e5c7e9a1b3d6'
down_revision = 'e4b6d8f0a2c5'
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
