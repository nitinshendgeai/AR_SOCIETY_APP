"""Real-PostgreSQL checks for the R11 remediation's SECURITY DEFINER procedures (Revision 18, Increment 3):
rbac_grant_permission, rbac_revoke_permission, rbac_grant_form, rbac_revoke_form.

These exist only as raw SQL inside an Alembic migration (alembic/versions/8b77ff95d111_...), not as SQLAlchemy ORM
metadata, so — unlike the rest of this test suite — they cannot be exercised against the default SQLite test
database: this file builds its schema by actually running the real migration chain, the only way to get them.

Skipped unless RBAC_TEST_PG_URL points at a THROWAWAY PostgreSQL database, e.g.
    RBAC_TEST_PG_URL=postgresql://postgres:postgres@localhost:5432/rbac_proc_test \\
        pytest tests/rbac/test_security_definer_procedures.py
The schema is built by `alembic upgrade head` against that URL and dropped (database recreated) after the run.
"""
import os
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

PG = os.environ.get("RBAC_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG, reason="RBAC_TEST_PG_URL not set")


@pytest.fixture(scope="module")
def pg():
    from pathlib import Path
    from alembic.config import Config
    from alembic.command import upgrade
    from app.core.config import settings

    # alembic/env.py reads settings.DATABASE_URL (the already-constructed, process-wide Settings singleton) rather
    # than os.environ, and the rest of this test suite's conftest.py has already imported it with the SQLite test
    # URL baked in by the time this fixture runs — so the override has to happen here, not via os.environ.
    previous_url = settings.DATABASE_URL
    settings.DATABASE_URL = PG
    try:
        cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
        cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
        upgrade(cfg, "head")
    finally:
        settings.DATABASE_URL = previous_url

    engine = sa.create_engine(PG)
    yield engine
    engine.dispose()


@pytest.fixture
def seed(pg):
    """One society, one shared role, one custom role of that society, one ordinary admin, one platform admin, one
    society_configurable permission, one platform_mandatory permission, one existing form — enough real rows to
    exercise every branch of all four procedures."""
    from app.models.society import Society
    from app.models.role import Role
    from app.models.user import User, UserStatus
    from app.models.permission import Permission
    from app.models.rbac.classification import PermissionTier
    from app.models.form import Form

    with Session(pg) as s:
        society = Society(name=f"RBAC Proc {uuid.uuid4().hex[:8]}", city="Pune", state="MH")
        s.add(society); s.flush()

        shared_role = Role(name=f"Shared {uuid.uuid4().hex[:8]}", society_id=None)
        custom_role = Role(name=f"Custom {uuid.uuid4().hex[:8]}", society_id=society.id)
        s.add_all([shared_role, custom_role]); s.flush()

        admin = User(email=f"admin{uuid.uuid4().hex[:8]}@rbac.test", full_name="Admin",
                     hashed_password="x", status=UserStatus.ACTIVE, is_superadmin=False)
        platform = User(email=f"super{uuid.uuid4().hex[:8]}@rbac.test", full_name="Super",
                        hashed_password="x", status=UserStatus.ACTIVE, is_superadmin=True)
        s.add_all([admin, platform]); s.flush()

        configurable = Permission(code=f"cfg_{uuid.uuid4().hex[:8]}", name="Configurable",
                                  tier=PermissionTier.SOCIETY_CONFIGURABLE)
        mandatory = Permission(code=f"man_{uuid.uuid4().hex[:8]}", name="Mandatory",
                               tier=PermissionTier.PLATFORM_MANDATORY)
        s.add_all([configurable, mandatory]); s.flush()

        form = s.query(Form).first()
        if form is None:
            form = Form(code=f"form_{uuid.uuid4().hex[:8]}", name="Test Form")
            s.add(form); s.flush()

        s.commit()
        return {
            "society_id": society.id, "shared_role_id": shared_role.id, "custom_role_id": custom_role.id,
            "admin_id": admin.id, "platform_id": platform.id,
            "configurable_id": configurable.id, "mandatory_id": mandatory.id, "form_id": form.id,
        }


def _call(pg, fn, *args):
    with pg.begin() as conn:
        conn.execute(sa.text(f"SELECT {fn}(:a, :b, :c)"), {"a": str(args[0]), "b": str(args[1]), "c": str(args[2])})


def test_an_ordinary_admin_cannot_grant_or_revoke_on_a_shared_role(pg, seed):
    with pytest.raises(sa.exc.DatabaseError, match="platform admin"):
        _call(pg, "rbac_grant_permission", seed["shared_role_id"], seed["configurable_id"], seed["admin_id"])
    with pytest.raises(sa.exc.DatabaseError, match="platform admin"):
        _call(pg, "rbac_revoke_permission", seed["shared_role_id"], seed["configurable_id"], seed["admin_id"])
    with pytest.raises(sa.exc.DatabaseError, match="platform admin"):
        _call(pg, "rbac_grant_form", seed["shared_role_id"], seed["form_id"], seed["admin_id"])
    with pytest.raises(sa.exc.DatabaseError, match="platform admin"):
        _call(pg, "rbac_revoke_form", seed["shared_role_id"], seed["form_id"], seed["admin_id"])


def test_a_platform_admin_can_grant_and_revoke_on_a_shared_role_and_it_is_recorded(pg, seed):
    from app.models.permission import RolePermission
    from app.models.rbac.grant_events import GrantEvent

    _call(pg, "rbac_grant_permission", seed["shared_role_id"], seed["configurable_id"], seed["platform_id"])
    with Session(pg) as s:
        rp = s.query(RolePermission).filter_by(role_id=seed["shared_role_id"], permission_id=seed["configurable_id"]).one()
        assert rp.originating_grant_event_id is not None
        event = s.get(GrantEvent, rp.originating_grant_event_id)
        assert event.event_type.value == "ordinary_grant"
        assert event.actor_user_id == seed["platform_id"]

    _call(pg, "rbac_revoke_permission", seed["shared_role_id"], seed["configurable_id"], seed["platform_id"])
    with Session(pg) as s:
        assert s.query(RolePermission).filter_by(role_id=seed["shared_role_id"], permission_id=seed["configurable_id"]).first() is None
        revoke_event = (s.query(GrantEvent)
                         .filter_by(role_id=seed["shared_role_id"], permission_id=seed["configurable_id"])
                         .filter(GrantEvent.event_type == "ordinary_revoke").one())
        assert revoke_event.actor_user_id == seed["platform_id"]


def test_an_ordinary_admin_can_grant_and_revoke_on_their_own_custom_role(pg, seed):
    from app.models.permission import RolePermission
    from app.models.form import RoleForm

    _call(pg, "rbac_grant_permission", seed["custom_role_id"], seed["configurable_id"], seed["admin_id"])
    with Session(pg) as s:
        assert s.query(RolePermission).filter_by(role_id=seed["custom_role_id"], permission_id=seed["configurable_id"]).first() is not None
    _call(pg, "rbac_revoke_permission", seed["custom_role_id"], seed["configurable_id"], seed["admin_id"])
    with Session(pg) as s:
        assert s.query(RolePermission).filter_by(role_id=seed["custom_role_id"], permission_id=seed["configurable_id"]).first() is None

    _call(pg, "rbac_grant_form", seed["custom_role_id"], seed["form_id"], seed["admin_id"])
    with Session(pg) as s:
        assert s.query(RoleForm).filter_by(role_id=seed["custom_role_id"], form_id=seed["form_id"]).first() is not None
    _call(pg, "rbac_revoke_form", seed["custom_role_id"], seed["form_id"], seed["admin_id"])
    with Session(pg) as s:
        assert s.query(RoleForm).filter_by(role_id=seed["custom_role_id"], form_id=seed["form_id"]).first() is None


def test_a_platform_mandatory_permission_cannot_be_granted_or_revoked_by_anyone(pg, seed):
    with pytest.raises(sa.exc.DatabaseError, match="platform_mandatory"):
        _call(pg, "rbac_grant_permission", seed["custom_role_id"], seed["mandatory_id"], seed["admin_id"])
    with pytest.raises(sa.exc.DatabaseError, match="platform_mandatory"):
        _call(pg, "rbac_grant_permission", seed["shared_role_id"], seed["mandatory_id"], seed["platform_id"])
    with pytest.raises(sa.exc.DatabaseError, match="platform_mandatory"):
        _call(pg, "rbac_revoke_permission", seed["custom_role_id"], seed["mandatory_id"], seed["admin_id"])


def test_granting_twice_is_idempotent_with_one_event(pg, seed):
    from app.models.permission import RolePermission
    from app.models.rbac.grant_events import GrantEvent

    _call(pg, "rbac_grant_permission", seed["custom_role_id"], seed["configurable_id"], seed["admin_id"])
    _call(pg, "rbac_grant_permission", seed["custom_role_id"], seed["configurable_id"], seed["admin_id"])
    with Session(pg) as s:
        rows = s.query(RolePermission).filter_by(role_id=seed["custom_role_id"], permission_id=seed["configurable_id"]).all()
        assert len(rows) == 1
        events = s.query(GrantEvent).filter_by(role_id=seed["custom_role_id"], permission_id=seed["configurable_id"]).all()
        assert len(events) == 1


def test_revoking_what_was_never_granted_is_a_no_op(pg, seed):
    from app.models.rbac.grant_events import GrantEvent

    _call(pg, "rbac_revoke_permission", seed["custom_role_id"], seed["configurable_id"], seed["admin_id"])
    with Session(pg) as s:
        assert s.query(GrantEvent).filter_by(role_id=seed["custom_role_id"], permission_id=seed["configurable_id"]).count() == 0
