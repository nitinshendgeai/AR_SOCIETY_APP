"""R11 remediation (Revision 18 §9, Increment 6): emergency override activation/clearance procedures.

Adds rbac_activate_emergency_override and rbac_clear_emergency_override, mirroring exactly what
app/api/routes/emergency_override.py's activate_emergency_override and clear_emergency_override do through the ORM
— the same relationship Increment 3's rbac_grant_permission/rbac_revoke_permission have to the Permission Matrix
endpoints: DB-layer defense-in-depth, not yet wired to the live endpoint (same deferred SQLite/Postgres coexistence
decision noted there).

Unlike the Increment 3 procedures, which allow an ordinary admin to act on their own society's custom role,
activating or clearing an emergency override is platform-admin-only regardless of the role's owner: it bypasses
the Permission Matrix entirely and creates a restoration obligation the worker must eventually resolve, a much
heavier mechanism than an ordinary grant warrants and one reserved for a genuine emergency (Revision 18 §9).

This migration changes no existing data or behaviour. D18 remains open and untouched.

Revision ID: f2a4c6e8b0d1
Revises: d1f6a8b3e725
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa

revision = "f2a4c6e8b0d1"
down_revision = "d1f6a8b3e725"
branch_labels = None
depends_on = None

_FUNCTIONS = (
    ("rbac_activate_emergency_override", "UUID, UUID, TEXT, UUID"),
    ("rbac_clear_emergency_override", "UUID, UUID"),
)


def upgrade() -> None:
    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION rbac_activate_emergency_override(
            p_role_id UUID, p_permission_id UUID, p_reason TEXT, p_actor_user_id UUID
        )
        RETURNS UUID
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_is_superadmin BOOLEAN;
            v_tier TEXT;
            v_activation_id UUID;
            v_event_id UUID;
            v_obligation_id UUID;
            v_already_granted BOOLEAN;
        BEGIN
            SELECT is_superadmin INTO STRICT v_is_superadmin FROM users WHERE id = p_actor_user_id;
            IF NOT v_is_superadmin THEN
                RAISE EXCEPTION 'rbac_activate_emergency_override: only a platform admin can activate an emergency override';
            END IF;

            IF p_reason IS NULL OR length(trim(p_reason)) < 10 THEN
                RAISE EXCEPTION 'rbac_activate_emergency_override: a documented reason of at least 10 characters is required';
            END IF;

            PERFORM 1 FROM roles WHERE id = p_role_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'rbac_activate_emergency_override: role % does not exist', p_role_id;
            END IF;

            SELECT tier::text INTO STRICT v_tier FROM permissions WHERE id = p_permission_id;
            IF v_tier = 'platform_mandatory' THEN
                RAISE EXCEPTION 'rbac_activate_emergency_override: a platform_mandatory permission is already granted to every role';
            END IF;

            INSERT INTO emergency_override_activations (id, role_id, permission_id, reason, activated_by_user_id,
                                                          clearance_state, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), p_role_id, p_permission_id, trim(p_reason), p_actor_user_id,
                    'active', now(), now(), true)
            RETURNING id INTO v_activation_id;

            SELECT EXISTS (SELECT 1 FROM role_permissions WHERE role_id = p_role_id AND permission_id = p_permission_id)
            INTO v_already_granted;

            IF NOT v_already_granted THEN
                INSERT INTO grant_events (id, event_type, role_id, permission_id, actor_user_id, context,
                                          created_at, updated_at, is_active)
                VALUES (gen_random_uuid(), 'emergency_override', p_role_id, p_permission_id, p_actor_user_id,
                        json_build_object('activation_id', v_activation_id), now(), now(), true)
                RETURNING id INTO v_event_id;

                INSERT INTO role_permissions (id, role_id, permission_id, originating_grant_event_id,
                                              created_at, updated_at, is_active)
                VALUES (gen_random_uuid(), p_role_id, p_permission_id, v_event_id, now(), now(), true);

                -- Only an activation that actually grants something gets a restoration obligation — see the
                -- matching note in app/api/routes/emergency_override.py's activate_emergency_override.
                INSERT INTO restoration_obligations (id, activation_id, created_at, updated_at, is_active)
                VALUES (gen_random_uuid(), v_activation_id, now(), now(), true)
                RETURNING id INTO v_obligation_id;

                INSERT INTO restoration_obligation_activations (id, obligation_id, milestone, created_at, updated_at, is_active)
                VALUES (gen_random_uuid(), v_obligation_id, 'ledger_recorded', now(), now(), true),
                       (gen_random_uuid(), v_obligation_id, 'primary_db_ingested', now(), now(), true),
                       (gen_random_uuid(), v_obligation_id, 'grant_blocking_effective', now(), now(), true);
            END IF;

            RETURN v_activation_id;
        END;
        $$;
    """))

    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION rbac_clear_emergency_override(p_activation_id UUID, p_actor_user_id UUID)
        RETURNS VOID
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_is_superadmin BOOLEAN;
            v_clearance_state TEXT;
        BEGIN
            SELECT is_superadmin INTO STRICT v_is_superadmin FROM users WHERE id = p_actor_user_id;
            IF NOT v_is_superadmin THEN
                RAISE EXCEPTION 'rbac_clear_emergency_override: only a platform admin can clear an emergency override';
            END IF;

            SELECT clearance_state::text INTO v_clearance_state
            FROM emergency_override_activations WHERE id = p_activation_id FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'rbac_clear_emergency_override: activation % does not exist', p_activation_id;
            END IF;

            IF v_clearance_state = 'cleared' THEN
                RETURN;  -- idempotent, same as the endpoint
            END IF;

            UPDATE emergency_override_activations
            SET clearance_state = 'cleared', cleared_at = now(), cleared_by_user_id = p_actor_user_id, updated_at = now()
            WHERE id = p_activation_id;
        END;
        $$;
    """))

    bind = op.get_bind()
    for role in ("rbac_app_runtime",):
        if bind.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": role}).first() is not None:
            for fn, sig in _FUNCTIONS:
                op.execute(sa.text(f"GRANT EXECUTE ON FUNCTION {fn}({sig}) TO {role}"))


def downgrade() -> None:
    for fn, sig in _FUNCTIONS:
        op.execute(sa.text(f"DROP FUNCTION IF EXISTS {fn}({sig})"))
