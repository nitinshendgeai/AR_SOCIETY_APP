"""Merge the Accounts Agent token-controls and Draft an Entry migration branches into a single Alembic head.

Revision ID: d2e4a6c8f0b3
Revises: b9e1c3a5d7f0, f1a3c5e7b9d2
Create Date: 2026-12-22

This is a graph-only merge. Both parent migrations descend from 543684aef60c and have independent, non-conflicting DDL
(assistant token controls: conversation counters, message reservations, usage counters and the AI reservations table; Draft
an Entry: the `accounts_agent_entry_drafts` table). No schema changes are performed here.
"""
revision = "d2e4a6c8f0b3"
down_revision = ("b9e1c3a5d7f0", "f1a3c5e7b9d2")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
