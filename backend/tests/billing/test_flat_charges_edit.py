"""Editing a fine or additional charge that is waiting for a bill."""
from datetime import date

from app.modules.billing.models.billing import FlatCharge
from tests.billing.test_maintenance_billing import _charge, _cycle, _rig

B = "/api/v1/billing"


def _fine(client, h, society, flat, **kw):
    body = {"society_id": str(society.id), "flat_id": str(flat.id), "kind": "fine", "title": "Water tanker",
            "amount": "300.00", "effective_date": str(date.today()), **kw}
    r = client.post(f"{B}/flat-charges", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _edit(client, h, charge_id, **kw):
    body = {"title": "Water tanker", "amount": "300.00", "effective_date": str(date.today()), **kw}
    return client.put(f"{B}/flat-charges/{charge_id}", headers=h, json=body)


def test_a_waiting_charge_is_edited_and_a_member_cannot(client, db):
    society, flat1, _f2, manager, resident, _o = _rig(db, "fe1")
    h = manager["headers"]
    cid = _fine(client, h, society, flat1)
    assert _edit(client, resident["headers"], cid, amount="1.00").status_code == 403
    r = _edit(client, h, cid, title="Tanker", amount="350.00", reason="Shortage")
    assert r.status_code == 200, r.text
    assert (r.json()["title"], r.json()["amount"], r.json()["reason"]) == ("Tanker", "350.00", "Shortage")


def test_a_charge_on_a_bill_or_cancelled_is_not_edited(client, db):
    society, flat1, flat2, manager, *_ = _rig(db, "fe2")
    h = manager["headers"]
    on_bill, dropped = _fine(client, h, society, flat1), _fine(client, h, society, flat2)
    assert client.post(f"{B}/flat-charges/{dropped}/cancel", headers=h, json={"reason": "mistake"}).status_code == 200
    _charge(client, h, society.id)
    cycle = _cycle(client, h, society.id).json()
    r = client.post(f"{B}/cycles/{cycle['id']}/generate-bills", headers=h)
    assert r.status_code in (200, 201), r.text
    assert _edit(client, h, on_bill, amount="500.00").status_code == 409
    assert _edit(client, h, dropped).status_code == 409


def test_a_billed_repeating_charge_stays_repeating(client, db):
    society, flat1, _f2, manager, *_ = _rig(db, "fe3")
    h = manager["headers"]
    cid = _fine(client, h, society, flat1, recurring=True)
    _charge(client, h, society.id)
    cycle = _cycle(client, h, society.id).json()
    assert client.post(f"{B}/cycles/{cycle['id']}/generate-bills", headers=h).status_code in (200, 201)
    assert _edit(client, h, cid, recurring=False).status_code == 409
    assert _edit(client, h, cid, recurring=True, amount="400.00").status_code == 200
    db.expire_all()
    assert str(db.query(FlatCharge).filter_by(society_id=society.id).one().amount) == "400.00"
