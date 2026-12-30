"""Real-PostgreSQL check for the Increment 5 backfill migration (d1f6a8b3e725): every pre-existing
role_permissions/role_forms row with no originating_grant_event_id gets one MIGRATION_PRESERVED event per role, and
the column is tightened to NOT NULL afterward.

Skipped unless RBAC_TEST_PG_URL points at a THROWAWAY PostgreSQL database — see
tests/rbac/test_security_definer_procedures.py's docstring for how to run this file; it uses the same pattern,
except this one runs the migration chain only up to just before d1f6a8b3e725, inserts legacy-style (NULL-provenance)
rows directly, then upgrades past it and checks the result — the whole point is to exercise the migration itself,
not just code that runs after it.
"""
import os
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

PG = os.environ.get("RBAC_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG, reason="RBAC_TEST_PG_URL not set")


def test_legacy_rows_are_backfilled_one_event_per_role_and_column_tightened():
    from pathlib import Path
    from alembic.config import Config
    from alembic.command import upgrade, downgrade
    from app.core.config import settings

    previous_url = settings.DATABASE_URL
    settings.DATABASE_URL = PG
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    try:
        # Other Postgres-only RBAC test files share this same throwaway database within one pytest run and may have
        # already driven it to head — this test needs the schema at a specific point *before* the backfill
        # migration, so it starts from a clean slate rather than assuming anything about prior state.
        reset_engine = sa.create_engine(PG)
        with reset_engine.begin() as conn:
            conn.execute(sa.text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        reset_engine.dispose()

        upgrade(cfg, "c4d8e2a6f913")  # everything up to, but not including, the backfill migration

        engine = sa.create_engine(PG)
        with engine.begin() as conn:
            role_id = str(uuid.uuid4())
            perm_id = str(uuid.uuid4())
            form_id = str(uuid.uuid4())
            conn.execute(sa.text(
                "INSERT INTO roles (id, name, created_at, updated_at, is_active) VALUES (:id, :n, now(), now(), true)"),
                {"id": role_id, "n": f"Legacy {uuid.uuid4().hex[:8]}"})
            conn.execute(sa.text(
                "INSERT INTO permissions (id, code, name, tier, created_at, updated_at, is_active) "
                "VALUES (:id, :c, 'Legacy Perm', 'society_configurable', now(), now(), true)"),
                {"id": perm_id, "c": f"legacy_{uuid.uuid4().hex[:8]}"})
            conn.execute(sa.text(
                "INSERT INTO forms (id, code, name, created_at, updated_at, is_active) "
                "VALUES (:id, :c, 'Legacy Form', now(), now(), true)"),
                {"id": form_id, "c": f"legacy_{uuid.uuid4().hex[:8]}"})
            conn.execute(sa.text(
                "INSERT INTO role_permissions (id, role_id, permission_id, originating_grant_event_id, "
                "created_at, updated_at, is_active) VALUES (gen_random_uuid(), :r, :p, NULL, now(), now(), true)"),
                {"r": role_id, "p": perm_id})
            conn.execute(sa.text(
                "INSERT INTO role_forms (id, role_id, form_id, originating_grant_event_id, "
                "created_at, updated_at, is_active) VALUES (gen_random_uuid(), :r, :f, NULL, now(), now(), true)"),
                {"r": role_id, "f": form_id})
        engine.dispose()

        upgrade(cfg, "d1f6a8b3e725")

        engine = sa.create_engine(PG)
        with Session(engine) as s:
            null_perms = s.execute(sa.text(
                "SELECT count(*) FROM role_permissions WHERE role_id = :r AND originating_grant_event_id IS NULL"),
                {"r": role_id}).scalar()
            null_forms = s.execute(sa.text(
                "SELECT count(*) FROM role_forms WHERE role_id = :r AND originating_grant_event_id IS NULL"),
                {"r": role_id}).scalar()
            assert null_perms == 0 and null_forms == 0

            events = s.execute(sa.text(
                "SELECT id, event_type FROM grant_events WHERE role_id = :r"), {"r": role_id}).all()
            assert len(events) == 1  # one event for this role, covering both the permission and the form row
            assert events[0].event_type == "migration_preserved"

            perm_event_id = s.execute(sa.text(
                "SELECT originating_grant_event_id FROM role_permissions WHERE role_id = :r"), {"r": role_id}).scalar()
            form_event_id = s.execute(sa.text(
                "SELECT originating_grant_event_id FROM role_forms WHERE role_id = :r"), {"r": role_id}).scalar()
            assert str(perm_event_id) == str(events[0].id)
            assert str(form_event_id) == str(events[0].id)

            not_null = s.execute(sa.text(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_name = 'role_permissions' AND column_name = 'originating_grant_event_id'")).scalar()
            assert not_null == "NO"
        engine.dispose()
    finally:
        engine = sa.create_engine(PG)
        with engine.begin() as conn:
            conn.execute(sa.text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        engine.dispose()
        settings.DATABASE_URL = previous_url
