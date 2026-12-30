"""R11 remediation (Revision 18, Increment 5): legacy grant-provenance backfill.

role_permissions.originating_grant_event_id and role_forms.originating_grant_event_id have been nullable since
Increment 1, because every row that predates the provenance ledger has no event to point to. Every row written
since then through the application (ordinary grants, the Increment 3 procedures) already sets it. This migration
closes the gap: it gives every remaining NULL row a MIGRATION_PRESERVED grant_event, then tightens both columns to
NOT NULL, exactly as app/models/permission.py's RolePermission docstring says will happen "in a later, separate
increment".

One event per role, not per row: a role's existing grants and form visibility were not individually decided by this
migration, they were simply already there, all for the same reason ("the R11 cutover found this role already
granted this"), so one event per role is the right amount of provenance — not a separate, individually meaningless
event for every single row. grant_events.role_id is NOT NULL, which is why the grouping key is the role and not
some migration-wide singleton event (no single role_id could represent every role at once).

This migration only touches rows that already lacked a value; nothing with an existing originating_grant_event_id
is changed. On an empty or fresh database (every CI run, every throwaway test database) there is nothing to
backfill and this is a no-op before the NOT NULL tightening, which always succeeds since the backfill guarantees no
NULL remains.

Revision ID: d1f6a8b3e725
Revises: c4d8e2a6f913
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa

revision = "d1f6a8b3e725"
down_revision = "c4d8e2a6f913"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TYPE grant_event_type ADD VALUE IF NOT EXISTS 'role_default'"))

    bind = op.get_bind()
    result = bind.execute(sa.text("""
        WITH roles_needing_backfill AS (
            SELECT DISTINCT role_id FROM role_permissions WHERE originating_grant_event_id IS NULL
            UNION
            SELECT DISTINCT role_id FROM role_forms WHERE originating_grant_event_id IS NULL
        ),
        inserted AS (
            INSERT INTO grant_events (id, event_type, role_id, actor_user_id, context, created_at, updated_at, is_active)
            SELECT gen_random_uuid(), 'migration_preserved', role_id, NULL,
                   '{"migration": "r11_legacy_cutover"}'::json, now(), now(), true
            FROM roles_needing_backfill
            RETURNING id, role_id
        ),
        updated_perms AS (
            UPDATE role_permissions rp SET originating_grant_event_id = inserted.id
            FROM inserted WHERE rp.role_id = inserted.role_id AND rp.originating_grant_event_id IS NULL
            RETURNING rp.id
        ),
        updated_forms AS (
            UPDATE role_forms rf SET originating_grant_event_id = inserted.id
            FROM inserted WHERE rf.role_id = inserted.role_id AND rf.originating_grant_event_id IS NULL
            RETURNING rf.id
        )
        SELECT (SELECT count(*) FROM updated_perms) AS perms_backfilled,
               (SELECT count(*) FROM updated_forms) AS forms_backfilled
    """)).first()
    if result is not None:
        print(f"[r11-backfill] role_permissions backfilled: {result.perms_backfilled}, "
              f"role_forms backfilled: {result.forms_backfilled}")

    op.alter_column("role_permissions", "originating_grant_event_id", nullable=False)
    op.alter_column("role_forms", "originating_grant_event_id", nullable=False)


def downgrade() -> None:
    op.alter_column("role_permissions", "originating_grant_event_id", nullable=True)
    op.alter_column("role_forms", "originating_grant_event_id", nullable=True)

    bind = op.get_bind()
    bind.execute(sa.text("""
        WITH backfill_events AS (
            SELECT id FROM grant_events
            WHERE event_type = 'migration_preserved' AND context->>'migration' = 'r11_legacy_cutover'
        )
        UPDATE role_permissions SET originating_grant_event_id = NULL
        WHERE originating_grant_event_id IN (SELECT id FROM backfill_events)
    """))
    bind.execute(sa.text("""
        WITH backfill_events AS (
            SELECT id FROM grant_events
            WHERE event_type = 'migration_preserved' AND context->>'migration' = 'r11_legacy_cutover'
        )
        UPDATE role_forms SET originating_grant_event_id = NULL
        WHERE originating_grant_event_id IN (SELECT id FROM backfill_events)
    """))
    bind.execute(sa.text(
        "DELETE FROM grant_events WHERE event_type = 'migration_preserved' AND context->>'migration' = 'r11_legacy_cutover'"
    ))
