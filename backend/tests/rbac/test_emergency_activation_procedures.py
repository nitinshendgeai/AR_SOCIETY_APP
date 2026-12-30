"""Real-PostgreSQL checks for the Increment 6 emergency override activation/clearance procedures:
rbac_activate_emergency_override and rbac_clear_emergency_override (alembic/versions/f2a4c6e8b0d1_...).

These are DB-layer defense-in-depth mirroring app/api/routes/emergency_override.py's ORM logic exactly — see that
migration's docstring. They are not called by the live endpoint; this file only confirms the two implementations
agree.

Skipped unless RBAC_TEST_PG_URL points at a THROWAWAY PostgreSQL database — see
tests/rbac/test_security_definer_procedures.py's docstring for how to run this file; it uses the same pattern.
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
    from app.models.role import Role
    from app.models.user import User, UserStatus
    from app.models.permission import Permission
    from app.models.rbac.classification import PermissionTier

    with Session(pg) as s:
        role = Role(name=f"Role {uuid.uuid4().hex[:8]}", society_id=None)
        admin = User(email=f"admin{uuid.uuid4().hex[:8]}@rbac.test", full_name="Admin",
                     hashed_password="x", status=UserStatus.ACTIVE, is_superadmin=False)
        platform = User(email=f"super{uuid.uuid4().hex[:8]}@rbac.test", full_name="Super",
                        hashed_password="x", status=UserStatus.ACTIVE, is_superadmin=True)
        s.add_all([role, admin, platform]); s.flush()

        configurable = Permission(code=f"cfg_{uuid.uuid4().hex[:8]}", name="Configurable",
                                  tier=PermissionTier.SOCIETY_CONFIGURABLE)
        mandatory = Permission(code=f"man_{uuid.uuid4().hex[:8]}", name="Mandatory",
                               tier=PermissionTier.PLATFORM_MANDATORY)
        s.add_all([configurable, mandatory]); s.flush()
        s.commit()
        return {
            "role_id": role.id, "admin_id": admin.id, "platform_id": platform.id,
            "configurable_id": configurable.id, "mandatory_id": mandatory.id,
        }


def _activate(pg, role_id, permission_id, reason, actor_id):
    with pg.begin() as conn:
        return conn.execute(
            sa.text("SELECT rbac_activate_emergency_override(:r, :p, :reason, :a)"),
            {"r": str(role_id), "p": str(permission_id), "reason": reason, "a": str(actor_id)},
        ).scalar()


def _clear(pg, activation_id, actor_id):
    with pg.begin() as conn:
        conn.execute(
            sa.text("SELECT rbac_clear_emergency_override(:act, :a)"),
            {"act": str(activation_id), "a": str(actor_id)},
        )


def test_an_ordinary_admin_cannot_activate_or_clear(pg, seed):
    with pytest.raises(sa.exc.DatabaseError, match="platform admin"):
        _activate(pg, seed["role_id"], seed["configurable_id"], "Production incident, need this now", seed["admin_id"])

    activation_id = _activate(pg, seed["role_id"], seed["configurable_id"], "Production incident, need this now",
                              seed["platform_id"])
    with pytest.raises(sa.exc.DatabaseError, match="platform admin"):
        _clear(pg, activation_id, seed["admin_id"])


def test_a_short_reason_is_refused(pg, seed):
    with pytest.raises(sa.exc.DatabaseError, match="documented reason"):
        _activate(pg, seed["role_id"], seed["configurable_id"], "too short", seed["platform_id"])


def test_a_platform_mandatory_permission_cannot_be_overridden(pg, seed):
    with pytest.raises(sa.exc.DatabaseError, match="platform_mandatory"):
        _activate(pg, seed["role_id"], seed["mandatory_id"], "Trying to override a mandatory permission here",
                  seed["platform_id"])


def test_activating_grants_the_permission_and_creates_a_restoration_obligation(pg, seed):
    from app.models.permission import RolePermission
    from app.models.rbac.grant_events import GrantEvent
    from app.models.rbac.emergency_override import RestorationObligation, RestorationObligationActivation

    activation_id = _activate(pg, seed["role_id"], seed["configurable_id"], "Production incident, need this now",
                              seed["platform_id"])
    with Session(pg) as s:
        rp = s.query(RolePermission).filter_by(role_id=seed["role_id"], permission_id=seed["configurable_id"]).one()
        event = s.get(GrantEvent, rp.originating_grant_event_id)
        assert event.event_type.value == "emergency_override"

        obligation = s.query(RestorationObligation).filter_by(activation_id=activation_id).one()
        assert obligation.resolved_at is None
        milestones = {m.milestone for m in s.query(RestorationObligationActivation)
                     .filter_by(obligation_id=obligation.id).all()}
        assert milestones == {"ledger_recorded", "primary_db_ingested", "grant_blocking_effective"}


def test_activating_an_already_granted_permission_creates_no_obligation(pg, seed):
    from app.models.permission import RolePermission
    from app.models.rbac.grant_events import GrantEvent, GrantEventType
    from app.models.rbac.emergency_override import RestorationObligation

    with Session(pg) as s:
        event = GrantEvent(event_type=GrantEventType.ORDINARY_GRANT, role_id=seed["role_id"])
        s.add(event); s.flush()
        s.add(RolePermission(role_id=seed["role_id"], permission_id=seed["configurable_id"],
                             originating_grant_event_id=event.id))
        s.commit()

    activation_id = _activate(pg, seed["role_id"], seed["configurable_id"], "Already granted, activating anyway",
                              seed["platform_id"])
    with Session(pg) as s:
        assert s.query(RestorationObligation).filter_by(activation_id=activation_id).first() is None
        rp = s.query(RolePermission).filter_by(role_id=seed["role_id"], permission_id=seed["configurable_id"]).one()
        assert rp.originating_grant_event_id is not None  # untouched: still the ordinary event, not emergency


def test_clearing_is_idempotent(pg, seed):
    from app.models.rbac.emergency_override import EmergencyOverrideActivation

    activation_id = _activate(pg, seed["role_id"], seed["configurable_id"], "Production incident, need this now",
                              seed["platform_id"])
    _clear(pg, activation_id, seed["platform_id"])
    with Session(pg) as s:
        a = s.get(EmergencyOverrideActivation, activation_id)
        first_cleared_at = a.cleared_at
        assert a.clearance_state.value == "cleared"

    _clear(pg, activation_id, seed["platform_id"])  # no-op, not an error
    with Session(pg) as s:
        a = s.get(EmergencyOverrideActivation, activation_id)
        assert a.cleared_at == first_cleared_at
