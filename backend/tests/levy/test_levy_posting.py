"""Posting an approved levy onto flat bills and tracking what has been paid."""
from datetime import timedelta
from decimal import Decimal as D

from app.modules.billing.models.billing import (
    BillStatus, BillingCycle, FlatCharge, FlatChargeStatus, MaintenanceBill,
)
from tests.billing.ledgers import ledger_id
from tests.levy.test_levy_plans import P, TODAY, _body, _society


def _approved(client, db, key, **kw):
    society, h, flats = _society(db, key)
    p = client.post(P, headers=h, json=_body(instalment_count=2, credit_ledger_id=ledger_id(client, h, society.id),
                                             **kw)).json()
    client.post(f"{P}/{p['id']}/approve", headers=h, json={"approved_on": str(TODAY), "approval_reference": "SGM 1"})
    return society, h, flats, p


def test_only_an_approved_plan_can_be_posted(client, db):
    society, h, flats = _society(db, "bp0")
    p = client.post(P, headers=h, json=_body()).json()
    assert client.post(f"{P}/{p['id']}/post", headers=h).status_code == 409
    assert client.get(f"{P}/{p['id']}/tracking", headers=h).status_code == 409


def test_posting_raises_one_charge_per_flat_per_instalment_and_is_repeatable(client, db):
    society, h, flats, p = _approved(client, db, "bp1")
    first = client.post(f"{P}/{p['id']}/post", headers=h).json()
    assert first["posted"] == 6 and first["already_posted"] == 0 and first["flats"] == 3 and D(first["total"]) == D(990000)
    again = client.post(f"{P}/{p['id']}/post", headers=h).json()
    assert again["posted"] == 0 and again["already_posted"] == 6
    charges = db.query(FlatCharge).filter(FlatCharge.society_id == society.id, FlatCharge.source_type == "levy").all()
    assert len(charges) == 6 and {c.charge_type.value for c in charges} == {"special_assessment"}
    assert len({c.effective_date for c in charges}) == 2
    t = client.get(f"{P}/{p['id']}/tracking", headers=h).json()
    assert D(t["posted"]) == D(990000) and D(t["settled"]) == 0 and D(t["outstanding"]) == D(990000)
    assert {i["state"] for f in t["flats"] for i in f["instalments"]} == {"pending"}


def test_tracking_follows_the_bill(client, db):
    society, h, flats, p = _approved(client, db, "bp2")
    client.post(f"{P}/{p['id']}/post", headers=h)
    fc = (db.query(FlatCharge).filter(FlatCharge.society_id == society.id, FlatCharge.flat_id == flats[0].id)
          .order_by(FlatCharge.effective_date).first())
    cycle = BillingCycle(society_id=society.id, name="c", cycle_start=TODAY, cycle_end=TODAY + timedelta(days=30),
                         due_date=TODAY + timedelta(days=40))
    db.add(cycle)
    db.flush()
    bill = MaintenanceBill(society_id=society.id, cycle_id=cycle.id, flat_id=flats[0].id, invoice_number="INV-1",
                           bill_status=BillStatus.ISSUED, bill_date=TODAY, due_date=cycle.due_date, subtotal=fc.amount,
                           total_amount=fc.amount, outstanding=fc.amount, paid_amount=0)
    db.add(bill)
    db.flush()
    fc.status, fc.bill_id = FlatChargeStatus.BILLED, bill.id
    db.commit()

    def first_state():
        t = client.get(f"{P}/{p['id']}/tracking", headers=h).json()
        f = next(x for x in t["flats"] if x["flat_id"] == str(flats[0].id))
        return t, f["instalments"][0]

    t, i = first_state()
    assert i["state"] == "billed" and i["invoice_number"] == "INV-1" and D(t["billed"]) == D(fc.amount)
    bill.paid_amount, bill.outstanding = D(1000), fc.amount - 1000
    db.commit()
    assert first_state()[1]["state"] == "partly_paid"
    bill.paid_amount, bill.outstanding, bill.bill_status = fc.amount, D(0), BillStatus.PAID
    db.commit()
    t, i = first_state()
    assert i["state"] == "paid" and D(t["settled"]) == D(fc.amount) and D(t["outstanding"]) == D(990000) - D(fc.amount)


def test_cancelling_withdraws_unbilled_charges_only(client, db):
    society, h, flats, p = _approved(client, db, "bp3")
    client.post(f"{P}/{p['id']}/post", headers=h)
    billed = db.query(FlatCharge).filter(FlatCharge.society_id == society.id).first()
    billed.status = FlatChargeStatus.BILLED
    db.commit()
    assert client.post(f"{P}/{p['id']}/cancel", headers=h, json={"reason": "Works dropped"}).status_code == 200
    db.expire_all()
    statuses = [c.status for c in db.query(FlatCharge).filter(FlatCharge.society_id == society.id).all()]
    assert statuses.count(FlatChargeStatus.CANCELLED) == 5 and statuses.count(FlatChargeStatus.BILLED) == 1
    assert client.post(f"{P}/{p['id']}/post", headers=h).status_code == 409
