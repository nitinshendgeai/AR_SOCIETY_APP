"""Accounts Agent: prepare corrections automatically (a per-society switch, on by default)

Revision ID: e8a9c1d3f5b7
Revises: d7f8b0c2e4a6
Create Date: 2026-12-05

When the agent is certain an entry is wrong it prepares the correction itself, for one person to approve. This switch lets a
society turn that off. Idempotent.
"""
import sqlalchemy as sa
from alembic import op

revision      = 'e8a9c1d3f5b7'
down_revision = 'd7f8b0c2e4a6'
branch_labels = None
depends_on    = None

TABLE, COLUMN = "accounts_agent_settings", "auto_prepare_corrections"


def _has_column(bind) -> bool:
    return COLUMN in {c["name"] for c in sa.inspect(bind).get_columns(TABLE)}


def upgrade():
    bind = op.get_bind()
    if not _has_column(bind):
        op.add_column(TABLE, sa.Column(COLUMN, sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade():
    bind = op.get_bind()
    if _has_column(bind):
        op.drop_column(TABLE, COLUMN)
