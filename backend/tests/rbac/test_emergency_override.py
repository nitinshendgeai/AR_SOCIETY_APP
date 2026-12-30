"""The emergency override activation/clearance API (R11 remediation, Revision 18 §9, Increment 6).

Application-layer only (ORM, testable on SQLite) — see app/api/routes/emergency_override.py's docstring for why
this, unlike the restoration worker it feeds, is not routed through a Postgres-only SECURITY DEFINER procedure.
"""
import uuid

import pytest

from app.core.security import create_access_token, hash_password
from app.models.permission import Permission, RolePermission
from app.models.rbac.classification import PermissionTier
from app.models.rbac.emergency_override import EmergencyOverrideActivation, RestorationObligation, \
    RestorationObligationActivation
from app.models.rbac.grant_events import GrantEvent, GrantEventType
from app.models.role import Role
from app.models.user import User, UserStatus
from tests.conftest import make_user, place_in, make_society

API = "/api/v1/emergency-overrides"


def _superadmin(db):
    user = User(email="super@eo.test", full_name="Super", hashed_password=hash_password("x"),
                status=UserStatus.ACTIVE, is_superadmin=True)
    db.add(user); db.commit(); db.refresh(user)
    token = create_access_token(str(user.id), {"roles": ["Platform Admin"]})
    return {"user": user, "headers": {"Authorization": f"Bearer {token}"}}


def _permission(db, code="eo_perm", tier=PermissionTier.SOCIETY_CONFIGURABLE):
    p = db.query(Permission).filter_by(code=code).first()
    if p is None:
        p = Permission(code=code, name=code, tier=tier)
        db.add(p); db.commit(); db.refresh(p)
    return p


@pytest.fixture
def rig(db):
    society = make_society(db, "Emergency Override Society")
    admin = place_in(db, make_user(db, "admin@eo.test", role="Society Admin"), society)
    place_in(db, make_user(db, "mgr@eo.test", role="Manager"), society)  # ensures the "Manager" role exists
    role = db.query(Role).filter_by(name="Manager").one()
    permission = _permission(db)
    mandatory = _permission(db, code="eo_mandatory", tier=PermissionTier.PLATFORM_MANDATORY)
    return {"society": society, "admin": admin, "super": _superadmin(db), "role": role,
            "permission": permission, "mandatory": mandatory}


def test_an_ordinary_admin_cannot_activate_or_clear(client, rig):
    body = {"role_id": str(rig["role"].id), "permission_id": str(rig["permission"].id),
             "reason": "Production incident, need this now"}
    r = client.post(f"{API}/", json=body, headers=rig["admin"]["headers"])
    assert r.status_code == 403

    r = client.post(f"{API}/", json=body, headers=rig["super"]["headers"])
    activation_id = r.json()["id"]
    r2 = client.post(f"{API}/{activation_id}/clear", headers=rig["admin"]["headers"])
    assert r2.status_code == 403


def test_a_reason_is_required_and_must_be_documented(client, rig):
    body = {"role_id": str(rig["role"].id), "permission_id": str(rig["permission"].id), "reason": "too short"}
    r = client.post(f"{API}/", json=body, headers=rig["super"]["headers"])
    assert r.status_code == 422


def test_a_platform_mandatory_permission_cannot_be_overridden(client, rig):
    body = {"role_id": str(rig["role"].id), "permission_id": str(rig["mandatory"].id),
            "reason": "Trying to override a mandatory permission"}
    r = client.post(f"{API}/", json=body, headers=rig["super"]["headers"])
    assert r.status_code == 409


def test_activating_grants_the_permission_and_creates_a_restoration_obligation(client, rig, db):
    body = {"role_id": str(rig["role"].id), "permission_id": str(rig["permission"].id),
            "reason": "Production incident, need this now"}
    r = client.post(f"{API}/", json=body, headers=rig["super"]["headers"])
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["clearance_state"] == "active"
    assert data["granted_by_this_activation"] is True

    rp = db.query(RolePermission).filter_by(role_id=rig["role"].id, permission_id=rig["permission"].id).one()
    event = db.query(GrantEvent).filter_by(id=rp.originating_grant_event_id).one()
    assert event.event_type == GrantEventType.EMERGENCY_OVERRIDE

    obligation = db.query(RestorationObligation).filter_by(activation_id=uuid.UUID(data["id"])).one()
    assert obligation.resolved_at is None
    milestones = {m.milestone for m in db.query(RestorationObligationActivation)
                 .filter_by(obligation_id=obligation.id).all()}
    assert milestones == {"ledger_recorded", "primary_db_ingested", "grant_blocking_effective"}


def test_activating_an_already_granted_permission_creates_no_obligation(client, rig, db):
    event = GrantEvent(event_type=GrantEventType.ORDINARY_GRANT, role_id=rig["role"].id)
    db.add(event); db.flush()
    db.add(RolePermission(role_id=rig["role"].id, permission_id=rig["permission"].id,
                          originating_grant_event_id=event.id))
    db.commit()

    body = {"role_id": str(rig["role"].id), "permission_id": str(rig["permission"].id),
            "reason": "Already granted, but activating anyway"}
    r = client.post(f"{API}/", json=body, headers=rig["super"]["headers"])
    assert r.status_code == 201
    data = r.json()
    assert data["granted_by_this_activation"] is False

    assert db.query(RestorationObligation).filter_by(activation_id=uuid.UUID(data["id"])).first() is None
    # the pre-existing grant is untouched (still points at the ordinary event, not an emergency one)
    rp = db.query(RolePermission).filter_by(role_id=rig["role"].id, permission_id=rig["permission"].id).one()
    assert rp.originating_grant_event_id == event.id


def test_clearing_is_idempotent(client, rig, db):
    body = {"role_id": str(rig["role"].id), "permission_id": str(rig["permission"].id),
            "reason": "Production incident, need this now"}
    activation_id = client.post(f"{API}/", json=body, headers=rig["super"]["headers"]).json()["id"]

    r1 = client.post(f"{API}/{activation_id}/clear", headers=rig["super"]["headers"])
    assert r1.status_code == 200 and r1.json()["clearance_state"] == "cleared"
    cleared_at_first = r1.json()["cleared_at"]

    r2 = client.post(f"{API}/{activation_id}/clear", headers=rig["super"]["headers"])
    assert r2.status_code == 200 and r2.json()["cleared_at"] == cleared_at_first  # unchanged, not re-cleared


def test_clearing_an_unknown_activation_is_404(client, rig):
    r = client.post(f"{API}/00000000-0000-0000-0000-000000000099/clear", headers=rig["super"]["headers"])
    assert r.status_code == 404


def test_listing_shows_newest_first_and_can_filter_to_active(client, rig, db):
    body1 = {"role_id": str(rig["role"].id), "permission_id": str(rig["permission"].id), "reason": "First incident, needs this"}
    a1 = client.post(f"{API}/", json=body1, headers=rig["super"]["headers"]).json()
    client.post(f"{API}/{a1['id']}/clear", headers=rig["super"]["headers"])

    permission2 = _permission(db, code="eo_perm_2")
    body2 = {"role_id": str(rig["role"].id), "permission_id": str(permission2.id), "reason": "Second incident, needs this"}
    a2 = client.post(f"{API}/", json=body2, headers=rig["super"]["headers"]).json()

    all_rows = client.get(f"{API}/", headers=rig["super"]["headers"]).json()
    ids_in_order = [row["id"] for row in all_rows if row["id"] in (a1["id"], a2["id"])]
    assert ids_in_order == [a2["id"], a1["id"]]  # newest first

    active_rows = client.get(f"{API}/?active_only=true", headers=rig["super"]["headers"]).json()
    active_ids = {row["id"] for row in active_rows}
    assert a2["id"] in active_ids and a1["id"] not in active_ids


def test_an_unknown_role_or_permission_is_404(client, rig):
    body = {"role_id": "00000000-0000-0000-0000-000000000099", "permission_id": str(rig["permission"].id),
            "reason": "Role does not exist"}
    assert client.post(f"{API}/", json=body, headers=rig["super"]["headers"]).status_code == 404

    body2 = {"role_id": str(rig["role"].id), "permission_id": "00000000-0000-0000-0000-000000000099",
             "reason": "Permission does not exist"}
    assert client.post(f"{API}/", json=body2, headers=rig["super"]["headers"]).status_code == 404
