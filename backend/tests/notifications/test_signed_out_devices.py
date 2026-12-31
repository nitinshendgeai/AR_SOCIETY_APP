"""Push alerts stop for a device that has been signed out, and a tenant can see which flats they rent."""
from app.models.tenant import Tenant
from app.services.push_service import PushService
from tests.conftest import make_flat, make_society, make_user, make_wing, place_in

API = "/api/v1"


def _login(client, email):
    r = client.post(f"{API}/auth/login", json={"email": email, "password": "Test@1234"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_signed_out_device_gets_no_more_alerts(client, db, monkeypatch):
    login = make_user(db, "push@out.test", role="Resident")
    place_in(db, login, make_society(db, "Push Society"))
    user = login["user"]
    lost, mine = _login(client, "push@out.test"), _login(client, "push@out.test")
    for headers, token in ((lost, "lost-phone-token"), (mine, "my-own-phone-token")):
        r = client.post(f"{API}/notifications/devices", json={"token": token, "platform": "android"}, headers=headers)
        assert r.status_code == 200, r.text

    sent = []
    monkeypatch.setattr(PushService, "enabled", classmethod(lambda cls: True))
    monkeypatch.setattr(PushService, "_message", classmethod(lambda cls, token, *a: token))
    monkeypatch.setattr(PushService, "_deliver", classmethod(lambda cls, messages, db=None: sent.extend(messages)))
    monkeypatch.setattr(PushService, "run_in_background", False)

    PushService.send_to_user(db, user.id, "Visitor", "At the gate")
    assert sorted(sent) == ["lost-phone-token", "my-own-phone-token"]

    assert client.post(f"{API}/auth/sessions/revoke-others", headers=mine).status_code == 200
    sent.clear()
    PushService.send_to_user(db, user.id, "Visitor", "At the gate")
    assert sent == ["my-own-phone-token"]


def test_tenancies_are_only_the_callers_own(client, db):
    society = make_society(db, "Tenancy Society")
    flat = make_flat(db, make_wing(db, society.id, "A").id, "101")
    tenant = make_user(db, "tenant@own.test", role="Tenant")
    other = make_user(db, "other@own.test", role="Tenant")
    for u in (tenant, other):
        place_in(db, u, society)
    db.add(Tenant(full_name="Meera", flat_id=flat.id, user_id=tenant["user"].id))
    db.commit()

    assert client.get(f"{API}/tenants/mine", headers=tenant["headers"]).json() == {"flat_ids": [str(flat.id)]}
    assert client.get(f"{API}/tenants/mine", headers=other["headers"]).json() == {"flat_ids": []}
