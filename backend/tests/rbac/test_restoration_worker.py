"""Real-PostgreSQL checks for the restoration-obligation sweep (R11 remediation, Revision 18, Increment 4):
app/modules/rbac/restoration.py and the rbac_purge_emergency_grant procedure it calls.

Skipped unless RBAC_TEST_PG_URL points at a THROWAWAY PostgreSQL database — see
tests/rbac/test_security_definer_procedures.py's docstring for how to run this file; it uses the same pattern.
"""
import os
import uuid
from datetime import datetime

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
    from app.models.permission import Permission, RolePermission
    from app.models.rbac.classification import PermissionTier
    from app.models.rbac.grant_events import GrantEvent, GrantEventType
    from app.models.rbac.emergency_override import EmergencyOverrideActivation, ClearanceState

    with Session(pg) as s:
        role = Role(name=f"Role {uuid.uuid4().hex[:8]}", society_id=None)
        actor = User(email=f"actor{uuid.uuid4().hex[:8]}@rbac.test", full_name="Actor",
                    hashed_password="x", status=UserStatus.ACTIVE, is_superadmin=False)
        permission = Permission(code=f"perm_{uuid.uuid4().hex[:8]}", name="Perm", tier=PermissionTier.SOCIETY_CONFIGURABLE)
        s.add_all([role, actor, permission]); s.flush()

        event = GrantEvent(event_type=GrantEventType.EMERGENCY_OVERRIDE, role_id=role.id,
                           permission_id=permission.id, actor_user_id=actor.id)
        s.add(event); s.flush()
        s.add(RolePermission(role_id=role.id, permission_id=permission.id, originating_grant_event_id=event.id))

        activation = EmergencyOverrideActivation(role_id=role.id, permission_id=permission.id, reason="test",
                                                  activated_by_user_id=actor.id, clearance_state=ClearanceState.ACTIVE)
        s.add(activation); s.flush()
        s.commit()
        return {"role_id": role.id, "permission_id": permission.id, "actor_id": actor.id, "activation_id": activation.id}


def _clear(pg, activation_id, actor_id):
    from app.models.rbac.emergency_override import EmergencyOverrideActivation, ClearanceState
    with Session(pg) as s:
        a = s.get(EmergencyOverrideActivation, activation_id)
        a.clearance_state = ClearanceState.CLEARED
        a.cleared_at = datetime.utcnow()
        a.cleared_by_user_id = actor_id
        s.commit()


def _add_obligation(pg, activation_id):
    from app.models.rbac.emergency_override import RestorationObligation
    with Session(pg) as s:
        ob = RestorationObligation(activation_id=activation_id)
        s.add(ob); s.commit()
        return ob.id


def test_sweep_ignores_an_obligation_whose_activation_is_still_active(pg, seed):
    from app.modules.rbac.restoration import sweep_once
    from app.models.permission import RolePermission

    _add_obligation(pg, seed["activation_id"])
    with Session(pg) as s:
        counts = sweep_once(s)
        assert counts == {"purged": 0, "converged": 0, "blocked": 0, "errors": 0}
        assert s.query(RolePermission).filter_by(role_id=seed["role_id"], permission_id=seed["permission_id"]).first() is not None


def test_sweep_purges_once_cleared_and_records_milestones(pg, seed):
    from app.modules.rbac.restoration import sweep_once
    from app.models.permission import RolePermission
    from app.models.rbac.emergency_override import RestorationObligation

    ob_id = _add_obligation(pg, seed["activation_id"])
    _clear(pg, seed["activation_id"], seed["actor_id"])

    with Session(pg) as s:
        counts = sweep_once(s)
        assert counts == {"purged": 1, "converged": 0, "blocked": 0, "errors": 0}
        assert s.query(RolePermission).filter_by(role_id=seed["role_id"], permission_id=seed["permission_id"]).first() is None
        ob = s.get(RestorationObligation, ob_id)
        assert ob.resolved_at is not None

    with Session(pg) as s:
        milestones = [r[0] for r in s.execute(
            sa.text("SELECT milestone FROM restoration_obligation_activations WHERE obligation_id = :oid ORDER BY created_at"),
            {"oid": str(ob_id)}).all()]
        assert milestones == ["purge_in_progress", "purge_converged"]


def test_sweep_blocks_while_a_second_activation_on_the_same_grant_is_still_open(pg, seed):
    from app.modules.rbac.restoration import sweep_once
    from app.models.rbac.emergency_override import EmergencyOverrideActivation, ClearanceState
    from app.models.permission import RolePermission

    ob_id = _add_obligation(pg, seed["activation_id"])
    with Session(pg) as s:
        second = EmergencyOverrideActivation(role_id=seed["role_id"], permission_id=seed["permission_id"], reason="second",
                                             activated_by_user_id=seed["actor_id"], clearance_state=ClearanceState.ACTIVE)
        s.add(second); s.commit()
        second_id = second.id
    _clear(pg, seed["activation_id"], seed["actor_id"])

    with Session(pg) as s:
        counts = sweep_once(s)
        assert counts == {"purged": 0, "converged": 0, "blocked": 1, "errors": 0}
        assert s.query(RolePermission).filter_by(role_id=seed["role_id"], permission_id=seed["permission_id"]).first() is not None

    # Clearing the second activation too now lets the sweep finally purge it.
    _clear(pg, second_id, seed["actor_id"])
    with Session(pg) as s:
        counts = sweep_once(s)
        assert counts == {"purged": 1, "converged": 0, "blocked": 0, "errors": 0}


def test_sweep_converges_without_deleting_an_independently_granted_permission(pg, seed):
    from app.modules.rbac.restoration import sweep_once
    from app.models.permission import RolePermission
    from app.models.rbac.grant_events import GrantEvent, GrantEventType

    ob_id = _add_obligation(pg, seed["activation_id"])
    with Session(pg) as s:
        # An ordinary admin separately granted the same permission while the emergency was still open.
        rp = s.query(RolePermission).filter_by(role_id=seed["role_id"], permission_id=seed["permission_id"]).one()
        ordinary = GrantEvent(event_type=GrantEventType.ORDINARY_GRANT, role_id=seed["role_id"],
                              permission_id=seed["permission_id"], actor_user_id=seed["actor_id"])
        s.add(ordinary); s.flush()
        rp.originating_grant_event_id = ordinary.id
        s.commit()
    _clear(pg, seed["activation_id"], seed["actor_id"])

    with Session(pg) as s:
        counts = sweep_once(s)
        assert counts == {"purged": 0, "converged": 1, "blocked": 0, "errors": 0}
        assert s.query(RolePermission).filter_by(role_id=seed["role_id"], permission_id=seed["permission_id"]).first() is not None


def test_the_full_activate_clear_sweep_loop_closes(pg):
    """End-to-end: the Increment 6 activation endpoint's exact ORM sequence (app/api/routes/emergency_override.py),
    run directly against real Postgres rather than through the HTTP layer the rest of that endpoint's tests use,
    followed by clearing and a real sweep — confirming the obligation and milestones Increment 6 creates are
    exactly what Increment 4's sweep expects, not just a shape the unit tests happen to agree on."""
    from app.models.role import Role
    from app.models.user import User, UserStatus
    from app.models.permission import Permission, RolePermission
    from app.models.rbac.classification import PermissionTier
    from app.models.rbac.grant_events import GrantEvent, GrantEventType
    from app.models.rbac.emergency_override import (
        EmergencyOverrideActivation, ClearanceState, RestorationObligation, RestorationObligationActivation,
    )
    from app.modules.rbac.restoration import sweep_once

    with Session(pg) as s:
        role = Role(name=f"Role {uuid.uuid4().hex[:8]}", society_id=None)
        actor = User(email=f"actor{uuid.uuid4().hex[:8]}@rbac.test", full_name="Actor",
                    hashed_password="x", status=UserStatus.ACTIVE, is_superadmin=True)
        permission = Permission(code=f"perm_{uuid.uuid4().hex[:8]}", name="Perm", tier=PermissionTier.SOCIETY_CONFIGURABLE)
        s.add_all([role, actor, permission]); s.flush()

        activation = EmergencyOverrideActivation(role_id=role.id, permission_id=permission.id,
                                                  reason="End-to-end loop test", activated_by_user_id=actor.id,
                                                  clearance_state=ClearanceState.ACTIVE)
        s.add(activation); s.flush()

        already_granted = s.query(RolePermission).filter_by(role_id=role.id, permission_id=permission.id).first() is not None
        assert not already_granted
        event = GrantEvent(event_type=GrantEventType.EMERGENCY_OVERRIDE, role_id=role.id, permission_id=permission.id,
                           actor_user_id=actor.id, context={"activation_id": str(activation.id)})
        s.add(event); s.flush()
        s.add(RolePermission(role_id=role.id, permission_id=permission.id, originating_grant_event_id=event.id))

        obligation = RestorationObligation(activation_id=activation.id)
        s.add(obligation); s.flush()
        for milestone in ("ledger_recorded", "primary_db_ingested", "grant_blocking_effective"):
            s.add(RestorationObligationActivation(obligation_id=obligation.id, milestone=milestone))
        s.commit()

        role_id, permission_id, activation_id, actor_id = role.id, permission.id, activation.id, actor.id

    # The permission is in effect while the override is active.
    with Session(pg) as s:
        assert s.query(RolePermission).filter_by(role_id=role_id, permission_id=permission_id).first() is not None

    # A sweep before clearing must not touch it.
    with Session(pg) as s:
        assert sweep_once(s) == {"purged": 0, "converged": 0, "blocked": 0, "errors": 0}
        assert s.query(RolePermission).filter_by(role_id=role_id, permission_id=permission_id).first() is not None

    # Clear it — same as the endpoint's clear_emergency_override.
    with Session(pg) as s:
        a = s.get(EmergencyOverrideActivation, activation_id)
        a.clearance_state = ClearanceState.CLEARED
        a.cleared_at = datetime.utcnow()
        a.cleared_by_user_id = actor_id
        s.commit()

    # The next sweep purges it: the loop this increment pair exists for has closed.
    with Session(pg) as s:
        assert sweep_once(s) == {"purged": 1, "converged": 0, "blocked": 0, "errors": 0}
        assert s.query(RolePermission).filter_by(role_id=role_id, permission_id=permission_id).first() is None
        ob = s.query(RestorationObligation).filter_by(activation_id=activation_id).one()
        assert ob.resolved_at is not None


def test_drain_stops_once_a_pass_makes_no_new_progress(pg, seed):
    from app.modules.rbac.worker import drain

    _add_obligation(pg, seed["activation_id"])  # left ACTIVE: every pass will see it and block, never resolve it

    with Session(pg) as s:
        result = drain(s)
        assert result["passes"] == 1
        assert result["purged"] == 0 and result["converged"] == 0
