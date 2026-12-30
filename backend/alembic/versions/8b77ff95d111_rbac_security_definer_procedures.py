"""R11 remediation (Revision 18, Increment 3): SECURITY DEFINER grant/revoke procedures.

Adds four database procedures — rbac_grant_permission, rbac_revoke_permission, rbac_grant_form, rbac_revoke_form —
that enforce, at the database layer, the same invariant the Increment 3 application-layer fix added to
app/api/routes/role.py: a shared (standard) role's matrix can only be changed by a platform admin, since every
society using that role is affected. They also refuse to grant or revoke a platform_mandatory permission (not
configurable at all) and record every real change in the grant_events provenance ledger.

Each procedure is SECURITY DEFINER, so it runs with its owner's privileges (today's single DATABASE_URL identity)
regardless of the caller's own grants — the mechanism that will let rbac_app_runtime keep only SELECT on
role_permissions/role_forms/grant_events once something actually revokes its direct write access to them, while
still being able to make a grant or revoke happen by calling one of these.

Not yet wired to anything: the FastAPI endpoints still write through the ORM directly, and Increment 2's roles still
grant rbac_app_runtime/rbac_worker_runtime direct DML on these tables. Routing the endpoints through these
procedures requires resolving how the SQLite-backed test suite (which cannot run a Postgres stored procedure) and
the Postgres-only production path coexist — a decision for a later increment, alongside narrowing those grants so
the two changes land together and the app is never left unable to write under the lower-privilege role.

This migration changes no existing data or behaviour. D18 remains open and untouched.

Revision ID: 8b77ff95d111
Revises: 9afca0a684aa
Create Date: 2026-12-30
"""
from alembic import op
import sqlalchemy as sa

revision = "8b77ff95d111"
down_revision = "9afca0a684aa"
branch_labels = None
depends_on = None

_FUNCTIONS = ("rbac_grant_permission", "rbac_revoke_permission", "rbac_grant_form", "rbac_revoke_form")


def upgrade() -> None:
    op.execute(sa.text("ALTER TYPE grant_event_type ADD VALUE IF NOT EXISTS 'ordinary_revoke'"))

    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION rbac_grant_permission(p_role_id UUID, p_permission_id UUID, p_actor_user_id UUID)
        RETURNS VOID
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_society_id UUID;
            v_is_superadmin BOOLEAN;
            v_tier TEXT;
            v_event_id UUID;
        BEGIN
            SELECT society_id INTO STRICT v_society_id FROM roles WHERE id = p_role_id;
            SELECT is_superadmin INTO STRICT v_is_superadmin FROM users WHERE id = p_actor_user_id;
            IF v_society_id IS NULL AND NOT v_is_superadmin THEN
                RAISE EXCEPTION 'rbac_grant_permission: a shared role''s matrix can only be changed by a platform admin';
            END IF;

            SELECT tier::text INTO STRICT v_tier FROM permissions WHERE id = p_permission_id;
            IF v_tier = 'platform_mandatory' THEN
                RAISE EXCEPTION 'rbac_grant_permission: a platform_mandatory permission is not granted through this path';
            END IF;

            INSERT INTO role_permission_obligation_slots (id, role_id, permission_id, version, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), p_role_id, p_permission_id, 0, now(), now(), true)
            ON CONFLICT (role_id, permission_id) DO NOTHING;
            PERFORM 1 FROM role_permission_obligation_slots WHERE role_id = p_role_id AND permission_id = p_permission_id FOR UPDATE;

            IF EXISTS (SELECT 1 FROM role_permissions WHERE role_id = p_role_id AND permission_id = p_permission_id) THEN
                RETURN;
            END IF;

            INSERT INTO grant_events (id, event_type, role_id, permission_id, actor_user_id, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), 'ordinary_grant', p_role_id, p_permission_id, p_actor_user_id, now(), now(), true)
            RETURNING id INTO v_event_id;

            INSERT INTO role_permissions (id, role_id, permission_id, originating_grant_event_id, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), p_role_id, p_permission_id, v_event_id, now(), now(), true);

            UPDATE role_permission_obligation_slots SET version = version + 1, updated_at = now()
            WHERE role_id = p_role_id AND permission_id = p_permission_id;
        END;
        $$;
    """))

    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION rbac_revoke_permission(p_role_id UUID, p_permission_id UUID, p_actor_user_id UUID)
        RETURNS VOID
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_society_id UUID;
            v_is_superadmin BOOLEAN;
            v_tier TEXT;
        BEGIN
            SELECT society_id INTO STRICT v_society_id FROM roles WHERE id = p_role_id;
            SELECT is_superadmin INTO STRICT v_is_superadmin FROM users WHERE id = p_actor_user_id;
            IF v_society_id IS NULL AND NOT v_is_superadmin THEN
                RAISE EXCEPTION 'rbac_revoke_permission: a shared role''s matrix can only be changed by a platform admin';
            END IF;

            SELECT tier::text INTO STRICT v_tier FROM permissions WHERE id = p_permission_id;
            IF v_tier = 'platform_mandatory' THEN
                RAISE EXCEPTION 'rbac_revoke_permission: a platform_mandatory permission cannot be revoked';
            END IF;

            INSERT INTO role_permission_obligation_slots (id, role_id, permission_id, version, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), p_role_id, p_permission_id, 0, now(), now(), true)
            ON CONFLICT (role_id, permission_id) DO NOTHING;
            PERFORM 1 FROM role_permission_obligation_slots WHERE role_id = p_role_id AND permission_id = p_permission_id FOR UPDATE;

            IF NOT EXISTS (SELECT 1 FROM role_permissions WHERE role_id = p_role_id AND permission_id = p_permission_id) THEN
                RETURN;
            END IF;

            DELETE FROM role_permissions WHERE role_id = p_role_id AND permission_id = p_permission_id;

            INSERT INTO grant_events (id, event_type, role_id, permission_id, actor_user_id, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), 'ordinary_revoke', p_role_id, p_permission_id, p_actor_user_id, now(), now(), true);

            UPDATE role_permission_obligation_slots SET version = version + 1, updated_at = now()
            WHERE role_id = p_role_id AND permission_id = p_permission_id;
        END;
        $$;
    """))

    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION rbac_grant_form(p_role_id UUID, p_form_id UUID, p_actor_user_id UUID)
        RETURNS VOID
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_society_id UUID;
            v_is_superadmin BOOLEAN;
            v_event_id UUID;
        BEGIN
            SELECT society_id INTO STRICT v_society_id FROM roles WHERE id = p_role_id;
            SELECT is_superadmin INTO STRICT v_is_superadmin FROM users WHERE id = p_actor_user_id;
            IF v_society_id IS NULL AND NOT v_is_superadmin THEN
                RAISE EXCEPTION 'rbac_grant_form: a shared role''s matrix can only be changed by a platform admin';
            END IF;
            PERFORM 1 FROM forms WHERE id = p_form_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'rbac_grant_form: form % does not exist', p_form_id;
            END IF;

            IF EXISTS (SELECT 1 FROM role_forms WHERE role_id = p_role_id AND form_id = p_form_id) THEN
                RETURN;
            END IF;

            INSERT INTO grant_events (id, event_type, role_id, form_id, actor_user_id, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), 'ordinary_grant', p_role_id, p_form_id, p_actor_user_id, now(), now(), true)
            RETURNING id INTO v_event_id;

            INSERT INTO role_forms (id, role_id, form_id, originating_grant_event_id, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), p_role_id, p_form_id, v_event_id, now(), now(), true);
        END;
        $$;
    """))

    op.execute(sa.text("""
        CREATE OR REPLACE FUNCTION rbac_revoke_form(p_role_id UUID, p_form_id UUID, p_actor_user_id UUID)
        RETURNS VOID
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_society_id UUID;
            v_is_superadmin BOOLEAN;
        BEGIN
            SELECT society_id INTO STRICT v_society_id FROM roles WHERE id = p_role_id;
            SELECT is_superadmin INTO STRICT v_is_superadmin FROM users WHERE id = p_actor_user_id;
            IF v_society_id IS NULL AND NOT v_is_superadmin THEN
                RAISE EXCEPTION 'rbac_revoke_form: a shared role''s matrix can only be changed by a platform admin';
            END IF;

            IF NOT EXISTS (SELECT 1 FROM role_forms WHERE role_id = p_role_id AND form_id = p_form_id) THEN
                RETURN;
            END IF;

            DELETE FROM role_forms WHERE role_id = p_role_id AND form_id = p_form_id;

            INSERT INTO grant_events (id, event_type, role_id, form_id, actor_user_id, created_at, updated_at, is_active)
            VALUES (gen_random_uuid(), 'ordinary_revoke', p_role_id, p_form_id, p_actor_user_id, now(), now(), true);
        END;
        $$;
    """))

    bind = op.get_bind()
    for role in ("rbac_app_runtime", "rbac_worker_runtime"):
        if bind.execute(sa.text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": role}).first() is not None:
            for fn in _FUNCTIONS:
                op.execute(sa.text(f"GRANT EXECUTE ON FUNCTION {fn}(UUID, UUID, UUID) TO {role}"))


def downgrade() -> None:
    for fn in _FUNCTIONS:
        op.execute(sa.text(f"DROP FUNCTION IF EXISTS {fn}(UUID, UUID, UUID)"))
    # 'ordinary_revoke' is not removed from grant_event_type: Postgres has no DROP VALUE, and no row can yet
    # reference it (nothing writes it until these functions, dropped above, are called).
    # EXECUTE grants to rbac_app_runtime/rbac_worker_runtime are dropped implicitly along with the functions.
