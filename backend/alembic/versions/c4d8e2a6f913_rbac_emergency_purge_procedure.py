"""R11 remediation (Revision 18, Increment 4): restoration-obligation purge procedure.

Adds the 'emergency_override_purged' grant_event_type value and a single SECURITY DEFINER procedure,
rbac_purge_emergency_grant(p_obligation_id), that the new rbac_worker process (app/modules/rbac/worker.py) calls to
resolve one cleared RestorationObligation.

The whole decision — is this permission still needed by another still-open emergency on the same role, is the
current grant even emergency-sourced, should it be revoked — is made inside this one function, in one transaction
that holds a row lock on the obligation for its duration. This is deliberate: Revision 18 §9.B's CONC-07 finding was
exactly a race between an obligation's clearance and its delayed purge: a Python-side check-then-act (check "still
needed?" in one query, revoke in a later one) leaves a window where a second, independent emergency activation for
the same (role, permission) can start after the check and have its grant torn down by this purge before its own
obligation exists to protect it.

Unlike the Increment 3 procedures, this one does not check whether the actor is a superadmin: it never grants or
revokes by anyone's request, only reverts a specific grant this database itself already recorded as emergency-only
once nothing still depends on it, which is cleanup of an already-approved exception rather than a new access
decision, and a shared role must be revertible the same as a custom one or a cleared emergency on a shared role
could never be restored.

Revision ID: c4d8e2a6f913
Revises: 8b77ff95d111
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa

revision = "c4d8e2a6f913"
down_revision = "8b77ff95d111"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TYPE grant_event_type ADD VALUE IF NOT EXISTS 'emergency_override_purged'"))

    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION rbac_purge_emergency_grant(p_obligation_id UUID)
        RETURNS TEXT
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_activation_id UUID;
            v_role_id UUID;
            v_permission_id UUID;
            v_clearance_state TEXT;
            v_still_needed BOOLEAN;
            v_origin_type TEXT;
        BEGIN
            SELECT activation_id INTO STRICT v_activation_id FROM restoration_obligations
            WHERE id = p_obligation_id FOR UPDATE;

            SELECT role_id, permission_id, clearance_state::text
              INTO STRICT v_role_id, v_permission_id, v_clearance_state
            FROM emergency_override_activations WHERE id = v_activation_id;

            IF v_clearance_state <> 'cleared' THEN
                RETURN 'blocked_not_cleared';
            END IF;

            SELECT EXISTS (
                SELECT 1 FROM emergency_override_activations
                WHERE role_id = v_role_id AND permission_id = v_permission_id
                  AND clearance_state = 'active' AND id <> v_activation_id
            ) INTO v_still_needed;
            IF v_still_needed THEN
                RETURN 'blocked_still_needed';
            END IF;

            SELECT ge.event_type::text INTO v_origin_type
            FROM role_permissions rp JOIN grant_events ge ON ge.id = rp.originating_grant_event_id
            WHERE rp.role_id = v_role_id AND rp.permission_id = v_permission_id;

            IF NOT FOUND THEN
                RETURN 'converged_already_absent';
            END IF;

            IF v_origin_type IS DISTINCT FROM 'emergency_override' THEN
                RETURN 'converged_independent_grant';
            END IF;

            DELETE FROM role_permissions WHERE role_id = v_role_id AND permission_id = v_permission_id;

            INSERT INTO grant_events (id, event_type, role_id, permission_id, actor_user_id, context,
                                      created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), 'emergency_override_purged', v_role_id, v_permission_id, NULL,
                    json_build_object('restoration_obligation_id', p_obligation_id, 'activation_id', v_activation_id),
                    now(), now(), true);

            INSERT INTO role_permission_obligation_slots (id, role_id, permission_id, version, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), v_role_id, v_permission_id, 0, now(), now(), true)
            ON CONFLICT (role_id, permission_id) DO NOTHING;
            UPDATE role_permission_obligation_slots SET version = version + 1, updated_at = now()
            WHERE role_id = v_role_id AND permission_id = v_permission_id;

            RETURN 'purged';
        END;
        $$;
    """))

    bind = op.get_bind()
    for role in ("rbac_worker_runtime",):
        if bind.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": role}).first() is not None:
            op.execute(sa.text(f"GRANT EXECUTE ON FUNCTION rbac_purge_emergency_grant(UUID) TO {role}"))


def downgrade() -> None:
    op.execute(sa.text("DROP FUNCTION IF EXISTS rbac_purge_emergency_grant(UUID)"))
    # 'emergency_override_purged' is not removed from grant_event_type: Postgres has no DROP VALUE, and no row can
    # yet reference it (nothing writes it until this function, dropped above, is called).
