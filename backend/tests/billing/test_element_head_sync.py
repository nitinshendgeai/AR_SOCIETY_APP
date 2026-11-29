"""Charge heads against their elements: a marker per element, a preview of the differences, and an action that brings
the heads back to the element's default."""
from decimal import Decimal

from tests.billing.test_budget_suggestions import _charge_from_element, _rig
from tests.billing.test_parking_zone_heads import _zone

B = "/api/v1/billing"


def _elements(client, h, sid):
    return {e["code"]: e for e in client.get(f"{B}/elements/{sid}", headers=h).json()}


def _set_default(client, h, el, basis, amount):
    r = client.patch(f"{B}/elements/{el['id']}", json={"default_basis": basis, "default_amount": amount}, headers=h)
    assert r.status_code == 200, r.text


def _setup(client, db, tag):
    society, admin, manager, _ = _rig(db, tag)
    els = _elements(client, manager, society.id)
    _set_default(client, manager, els["lift_maintenance"], "per_sqft", "2.00")       # head will bill 1.80
    _set_default(client, manager, els["security"], "per_sqft", "2.90")               # head bills 2.90
    _set_default(client, manager, els["housekeeping"], "per_sqft", "3.15")           # head bills actual expenses
    _set_default(client, manager, els["pest_control"], "fixed", "100.00")            # head bills the same, but a budget
    lift = _charge_from_element(client, manager, society.id, "lift_maintenance", basis="per_sqft", default_amount="1.80")
    sec = _charge_from_element(client, manager, society.id, "security", basis="per_sqft", default_amount="2.90")
    hk = _charge_from_element(client, manager, society.id, "housekeeping", basis="per_sqft", default_amount="1",
                              auto_from_expenses=True, expense_mode="period")
    pest = _charge_from_element(client, manager, society.id, "pest_control", basis="budget_equal", default_amount="1200")
    cctv = _charge_from_element(client, manager, society.id, "cctv", default_amount="5")      # element has no default amount
    return society, manager, {"lift": lift, "sec": sec, "hk": hk, "pest": pest, "cctv": cctv}


def test_every_element_is_marked_by_what_its_charge_head_bills(client, db):
    society, h, heads = _setup(client, db, "es1")
    els = _elements(client, h, society.id)
    assert els["lift_maintenance"]["billing_status"] == "differs"
    assert "1.80" in els["lift_maintenance"]["billing_note"] and "2.00" in els["lift_maintenance"]["billing_note"]
    assert els["security"]["billing_status"] == "in_sync"
    assert els["housekeeping"]["billing_status"] == "actual_expenses"
    assert els["pest_control"]["billing_status"] == "differs"
    assert els["cctv"]["billing_status"] == "no_default"
    assert els["property_tax"]["billing_status"] == "no_head"


def test_the_preview_lists_only_the_heads_that_differ(client, db):
    society, h, heads = _setup(client, db, "es2")
    p = client.get(f"{B}/elements/{society.id}/head-sync", headers=h).json()
    assert p["count"] == 2
    rows = {r["head_name"]: r for r in p["differences"]}
    lift = next(r for n, r in rows.items() if "Lift" in n)
    assert lift["from_label"] == "₹1.80 / sq ft / month" and lift["to_label"] == "₹2.00 / sq ft / month"
    pest = next(r for n, r in rows.items() if "Pest" in n)
    assert pest["from_label"] == "₹1,200.00 / yr, split equally" and pest["to_label"] == "₹100.00 / flat / month"


def test_apply_copies_the_default_and_leaves_the_rest_alone(client, db):
    society, h, heads = _setup(client, db, "es3")
    r = client.post(f"{B}/elements/{society.id}/head-sync", json={"head_ids": [
        heads["lift"]["id"], heads["sec"]["id"], heads["hk"]["id"], heads["cctv"]["id"]]}, headers=h)
    assert r.status_code == 200, r.text
    out = r.json()
    assert [c["name"] for c in out["changed"]] == [heads["lift"]["name"]] and out["changed"][0]["now"] == "₹2.00 / sq ft / month"
    reasons = {s["name"]: s["reason"] for s in out["skipped"]}
    assert "Already bills" in reasons[heads["sec"]["name"]]
    assert "actual expenses" in reasons[heads["hk"]["name"]]
    assert "no default amount" in reasons[heads["cctv"]["name"]]
    charges = {c["id"]: c for c in client.get(f"{B}/charges/{society.id}", headers=h).json()}
    assert Decimal(charges[heads["lift"]["id"]]["default_amount"]) == Decimal("2.00")
    assert charges[heads["hk"]["id"]]["auto_from_expenses"] is True                       # untouched
    assert Decimal(charges[heads["pest"]["id"]]["default_amount"]) == Decimal("1200")     # not chosen, not changed
    again = client.get(f"{B}/elements/{society.id}/head-sync", headers=h).json()
    assert [r["head_name"] for r in again["differences"]] == [heads["pest"]["name"]]
    assert _elements(client, h, society.id)["lift_maintenance"]["billing_status"] == "in_sync"


def test_a_parking_zone_head_is_left_to_the_parking_form(client, db):
    society, admin, manager, _ = _rig(db, "es4")
    tower = _zone(db, society)
    db.commit()
    els = _elements(client, manager, society.id)
    _set_default(client, manager, els["tower_parking_amc"], "fixed", "300.00")
    head = _charge_from_element(client, manager, society.id, "tower_parking_amc", default_amount="250",
                                parking_zone_id=str(tower.id))
    assert _elements(client, manager, society.id)["tower_parking_amc"]["billing_status"] == "parking_form"
    assert client.get(f"{B}/elements/{society.id}/head-sync", headers=manager).json()["count"] == 0
    out = client.post(f"{B}/elements/{society.id}/head-sync", json={"head_ids": [head["id"]]}, headers=manager).json()
    assert out["changed"] == [] and "parking" in out["skipped"][0]["reason"].lower()


def test_sync_is_for_managers_of_that_society_only(client, db):
    from tests.conftest import make_society, make_user, place_in
    society, h, heads = _setup(client, db, "es5")
    other = make_society(db, "Elsewhere Sync Society")
    outsider = place_in(db, make_user(db, "outsider@sync.test", role="Manager"), other)
    mine = place_in(db, make_user(db, "insider@sync.test", role="Manager"), society)
    body = {"head_ids": [heads["lift"]["id"]]}
    assert client.post(f"{B}/elements/{society.id}/head-sync", json=body, headers=outsider["headers"]).status_code == 403
    assert client.get(f"{B}/elements/{society.id}/head-sync", headers=outsider["headers"]).status_code == 403
    assert client.get(f"{B}/elements/{society.id}/head-sync").status_code in (401, 403)
    assert client.post(f"{B}/elements/{society.id}/head-sync", json={"head_ids": []}, headers=mine["headers"]).status_code == 422
    assert client.post(f"{B}/elements/{society.id}/head-sync", json=body, headers=mine["headers"]).status_code == 200
