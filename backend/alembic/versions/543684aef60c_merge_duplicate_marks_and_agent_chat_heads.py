"""Merge the duplicate-marks and Accounts Agent chat migration branches into a single Alembic head.

Revision ID: 543684aef60c
Revises: a1d7c3e9b5f2, e8a0c2d4f6b5
Create Date: 2026-12-20

This is a graph-only merge. Both parent migrations descend from e7a9c1d3f5b8 and have independent, non-conflicting DDL
(duplicate marks on one side; the Accounts Agent remarks, auto-correction switch, notification outbox, knowledge base
and assistant conversation tables on the other). No schema changes are performed here.
"""
revision = "543684aef60c"
down_revision = ("a1d7c3e9b5f2", "e8a0c2d4f6b5")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
