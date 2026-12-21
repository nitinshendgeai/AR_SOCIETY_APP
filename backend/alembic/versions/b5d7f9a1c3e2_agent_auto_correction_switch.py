"""Accounts Agent: per-society automatic-correction switch (platform administrator only, off by default)

Revision ID: b5d7f9a1c3e2
Revises: a4c6e8b0d2f1
"""
import sqlalchemy as sa
from alembic import op

revision = 'b5d7f9a1c3e2'
down_revision = 'a4c6e8b0d2f1'
branch_labels = None
depends_on = None

TABLE, COLUMN = 'accounts_agent_settings', 'auto_correction_enabled'


def upgrade():
    cols = {c['name'] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}
    if COLUMN not in cols:
        op.add_column(TABLE, sa.Column(COLUMN, sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    cols = {c['name'] for c in sa.inspect(op.get_bind()).get_columns(TABLE)}
    if COLUMN in cols:
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_column(COLUMN)
