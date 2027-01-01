"""Stage 1: settings and ledger set-up, shifting requests, and their approval by a second person."""
import uuid
from decimal import Decimal

from app.models.audit_log import AuditLog
from app.modules.accounts.models.accounts import Account, AccountGroup
from tests.accounts.test_accounts import API as ACCOUNTS, _ledgers
from tests.shifting.helpers import API, act, approved, ask, configure, login, rig


def _count(db, model, **kw):
    return db.query(model).filter_by(**kw).count()


def test_nothing_is_made_for_a_society_until_it_saves_the_settings(client, db):
    r = rig(client, db, "s1a")
    _ledgers(client, r["manager"]["headers"], r["sid"])          # the standard chart
    assert _count(db, AccountGroup, society_id=r["society"].id, system_key="shifting_charges") == 0
    got = client.get(f"{API}/settings/{r['sid']}", headers=r["owner"]["headers"]).json()
    assert got == {"configured": False}
    ask(client, r, expect=409)


def test_saving_the_settings_makes_one_group_and_two_ledgers_and_never_twice(client, db):
    r = rig(client, db, "s1b")
    out = configure(client, r)
    assert out["account_group"] == "Shifting Charges Received"
    assert out["inward_ledger"]["name"] == "Inward Shifting Charges"
    assert out["outward_ledger"]["name"] == "Outward Shifting Charges"
    assert Decimal(out["inward_amount"]) == Decimal(out["outward_amount"]) == 5000
    again = configure(client, r, outward_amount="6000")
    assert again["outward_ledger"]["id"] == out["outward_ledger"]["id"]
    assert _count(db, AccountGroup, society_id=r["society"].id, name="Shifting Charges Received") == 1
    assert db.query(Account).filter(Account.society_id == r["society"].id,
                                    Account.name.like("%Shifting Charges")).count() == 2
    # the standard chart is all still there
    assert "members_dues" in _ledgers(client, r["manager"]["headers"], r["sid"])


def test_an_existing_ledger_of_that_name_is_moved_only_when_confirmed(client, db):
    r = rig(client, db, "s1c")
    h = r["manager"]["headers"]
    ledgers = _ledgers(client, h, r["sid"])
    misc = db.get(Account, uuid.UUID(ledgers["misc_income"]["id"]))
    made = client.post(f"{ACCOUNTS}/ledgers", headers=h, json={
        "society_id": r["sid"], "group_id": str(misc.group_id), "name": "Inward Shifting Charges"}).json()
    configure(client, r, expect=409)
    assert _count(db, AccountGroup, society_id=r["society"].id, name="Shifting Charges Received") == 0
    out = configure(client, r, move_existing_ledgers=True)
    assert out["inward_ledger"]["id"] == made["id"]


def test_gst_cannot_be_switched_on_and_settings_are_the_committees(client, db):
    r = rig(client, db, "s1d")
    configure(client, r, gst_enabled=True, expect=422)
    configure(client, r, who="manager", expect=403)
    configure(client, r, who="owner", expect=403)
    configure(client, r, inward_amount="0", expect=422)


def test_owner_and_co_owner_ask_for_their_own_flat_only(client, db):
    r = rig(client, db, "s1e")
    configure(client, r)
    first = ask(client, r, who="owner")
    assert first["request_number"].startswith("SHF/") and first["request_number"].endswith("/0001")
    assert first["owner_name"] == "owner s1e" and first["status"] == "submitted"
    assert Decimal(first["amount"]) == 5000
    second = ask(client, r, who="co_owner", kind="inward")
    assert second["owner_name"] == "owner s1e" and second["request_number"].endswith("/0002")
    ask(client, r, who="owner", flat="flat2", expect=403)
    ask(client, r, who="family", expect=403)
    tenant = login(db, r["society"], "Tenant", "s1e-ten@t.com")
    r["tenant"] = tenant
    ask(client, r, who="tenant", expect=403)


def test_one_open_request_per_flat_and_direction(client, db):
    r = rig(client, db, "s1f")
    configure(client, r)
    req = ask(client, r)
    ask(client, r, who="owner", expect=409)
    ask(client, r, kind="inward")                                      # the other direction is its own request
    act(client, r, req, "withdraw", "manager", reason="Wrong date")
    again = ask(client, r)                                             # closed: the next one can be made
    assert again["id"] != req["id"]


def test_the_creator_never_approves_their_own_request(client, db):
    r = rig(client, db, "s1g")
    configure(client, r)
    req = ask(client, r, who="secretary")
    assert req["can_decide"] is False
    act(client, r, req, "approve", "secretary", expect=403)
    act(client, r, req, "reject", "secretary", expect=403, reason="no")
    done = act(client, r, req, "approve", "admin")
    assert done["status"] == "approved" and done["decided_by_name"]
    act(client, r, req, "approve", "admin", expect=409)


def test_whoever_changed_a_request_cannot_approve_it_either(client, db):
    r = rig(client, db, "s1h")
    configure(client, r)
    req = ask(client, r, who="owner")
    res = client.patch(f"{API}/requests/{req['id']}", headers=r["secretary"]["headers"], json={"remarks": "Lift needed"})
    assert res.status_code == 200, res.text
    act(client, r, req, "approve", "secretary", expect=403)
    act(client, r, req, "approve", "admin")


def test_who_may_approve(client, db):
    r = rig(client, db, "s1i")
    configure(client, r)
    req = ask(client, r, who="owner")
    for who in ("owner", "co_owner", "manager", "member"):
        act(client, r, req, "approve", who, expect=403)
    act(client, r, req, "reject", "admin", expect=422, reason="  ")
    assert act(client, r, req, "reject", "admin", reason="Flat not let")["status"] == "rejected"


def test_who_sees_what_and_nothing_crosses_societies(client, db):
    r = rig(client, db, "s1j")
    other = rig(client, db, "s1k")
    configure(client, r)
    configure(client, other)
    mine = ask(client, r, who="owner")
    theirs = ask(client, r, flat="flat2")
    listed = lambda who: [x["id"] for x in client.get(f"{API}/requests/society/{r['sid']}",
                                                      headers=r[who]["headers"]).json()]
    assert set(listed("manager")) == {mine["id"], theirs["id"]}
    assert listed("co_owner") == [mine["id"]]
    assert listed("family") == []
    assert client.get(f"{API}/requests/{theirs['id']}", headers=r["owner"]["headers"]).status_code == 404
    o = other["admin"]["headers"]
    assert client.get(f"{API}/requests/{mine['id']}", headers=o).status_code == 404
    assert client.post(f"{API}/requests/{mine['id']}/approve", headers=o, json={}).status_code == 404
    assert client.get(f"{API}/requests/society/{r['sid']}", headers=o).status_code == 403
    assert client.put(f"{API}/settings/{r['sid']}", headers=o, json={}).status_code == 403
    assert client.get(f"{API}/settings/{r['sid']}", headers=o).status_code == 403
    r["stranger"] = other["manager"]
    ask(client, r, who="stranger", expect=403)


def test_documents_and_the_audit_trail(client, db):
    r = rig(client, db, "s1l")
    configure(client, r)
    req = ask(client, r, who="owner")
    url = f"{API}/requests/{req['id']}/documents"
    bad = client.post(url, headers=r["owner"]["headers"], files={"file": ("a.txt", b"hi", "text/plain")})
    assert bad.status_code == 422
    good = client.post(url, headers=r["owner"]["headers"], files={"file": ("a.pdf", b"%PDF-1", "application/pdf")})
    assert good.status_code == 201, good.text
    doc = f"{API}/documents/{good.json()['id']}"
    assert client.get(doc, headers=r["manager"]["headers"]).content == b"%PDF-1"
    assert client.get(doc, headers=r["family"]["headers"]).status_code == 404
    act(client, r, req, "approve", "admin")
    actions = [a.action.value for a in db.query(AuditLog).filter(AuditLog.entity_id == req["id"]).all()]
    assert {"CREATE", "UPDATE", "APPROVE"} <= set(actions)


def test_withdrawing_an_approved_request_keeps_who_approved_it(client, db):
    r = rig(client, db, "s1m")
    configure(client, r)
    req = ask(client, r, who="owner")
    approved = act(client, r, req, "approve", "admin")
    act(client, r, req, "withdraw", "owner", expect=403, reason="Changed plans")
    gone = act(client, r, req, "withdraw", "manager", reason="Changed plans")
    assert gone["status"] == "withdrawn" and gone["decided_by_name"] == approved["decided_by_name"]
    assert gone["decided_at"] == approved["decided_at"]


def test_what_each_person_is_offered(client, db):
    r = rig(client, db, "cap")
    configure(client, r)
    me = lambda who: client.get(f"{API}/me", headers=r[who]["headers"]).json()
    office, owner, family = me("manager"), me("owner"), me("family")
    assert office["can_create"] and office["can_collect"] and not office["can_approve"] and len(office["flats"]) == 2
    assert not office["can_configure"] and me("admin")["can_configure"]
    assert not owner["is_office"] and [f["id"] for f in owner["flats"]] == [str(r["flat1"].id)]
    assert family["flats"] == [] and owner["outward_amount"] == "5000.00"
    url = f"{API}/flats/{r['flat1'].id}/people"
    assert client.get(url, headers=r["owner"]["headers"]).json()["owner_name"]
    assert client.get(url, headers=r["family"]["headers"]).status_code == 404
    assert client.get(f"{API}/flats/{r['flat2'].id}/people", headers=r["owner"]["headers"]).status_code == 404
    req = approved(client, r, who="secretary")
    seen = lambda who: client.get(f"{API}/requests/{req['id']}", headers=r[who]["headers"]).json()
    assert seen("admin")["can_settle"] and not seen("secretary")["can_settle"] and not seen("owner")["can_settle"]
    assert seen("manager")["can_withdraw"] and not seen("owner")["can_withdraw"]
