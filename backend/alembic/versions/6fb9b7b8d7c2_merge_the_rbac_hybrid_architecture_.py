"""Merge the RBAC hybrid-architecture schema and bill-email heads

Revision ID: 6fb9b7b8d7c2
Revises: a3f5c7e9b1d4, a9d2f4c6e8b1
Create Date: 2026-12-30 03:43:36.764730

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '6fb9b7b8d7c2'
down_revision: Union[str, None] = ('a3f5c7e9b1d4', 'a9d2f4c6e8b1')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
