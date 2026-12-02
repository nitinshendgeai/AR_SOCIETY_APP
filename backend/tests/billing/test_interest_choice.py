"""Interest on arrears is the person's choice when the bills are made: the app asks (and says how much), and when the
answer is no the arrears are carried on the bills with no interest charged, and nothing is marked as counted so a later
cycle can still charge it. Left out of the request, interest is charged as it always was."""
import json
from decimal import Decimal
from uuid import UUID

from app.modules.billing.models.billing import MaintenanceBill
from tests.billing.test_interest_waivers import API, TODAY, _arrears, _cycle

# Arrears here: one ₹3,650 bill that fell due 30 days ago, 12% p.a. → ₹36.00


def _interest_line(bill):
    return next((li for li in bill.line_items if li.description.startswith("Interest on arrears")), None)


def _earlier(db, flat, current_cycle):
    return db.query(MaintenanceBill).filter(MaintenanceBill.flat_id == flat.id,
                                            MaintenanceBill.cycle_id != UUID(current_cycle)).one()


def test_the_preview_says_how_much_interest_the_bills_would_carry(client, db):
    society, flat, h, _admin = _arrears(client, db, "ic1")
    cycle = _cycle(client, h, society.id, name="Current")
    p = client.get(f"{API}/cycles/{cycle}/preview", headers=h).json()
    assert p["interest"] == {"total": "36.00", "flats": 1, "rate_pct": "12"}


def test_leaving_interest_out_carries_the_arrears_without_interest_and_counts_nothing(client, db):
    society, flat, h, _admin = _arrears(client, db, "ic2")
    cycle = _cycle(client, h, society.id, name="Current")
    r = client.post(f"{API}/cycles/{cycle}/generate-bills", params={"charge_interest": "false"}, headers=h)
    assert r.status_code == 200, r.text
    db.expire_all()
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle), flat_id=flat.id).one()
    assert _interest_line(bill) is None and bill.interest_working is None
    assert bill.previous_dues == Decimal("3650.00")                      # the arrears themselves still come forward
    assert _earlier(db, flat, cycle).arrears_interest_upto is None       # nothing counted: a later cycle can charge it


def test_the_choice_can_be_changed_when_the_bills_are_made_again(client, db):
    society, flat, h, _admin = _arrears(client, db, "ic3")
    cycle = _cycle(client, h, society.id, name="Current")
    assert client.post(f"{API}/cycles/{cycle}/generate-bills", params={"charge_interest": "false"},
                       headers=h).status_code == 200
    # now yes: the interest is charged, and the earlier bill is marked counted up to today
    assert client.post(f"{API}/cycles/{cycle}/regenerate-bills", params={"charge_interest": "true"},
                       headers=h).status_code == 200
    db.expire_all()
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle), flat_id=flat.id).one()
    assert Decimal(_interest_line(bill).total) == Decimal("36.00")
    assert _earlier(db, flat, cycle).arrears_interest_upto == TODAY
    # and no again: the days are given back, as for any regenerate
    assert client.post(f"{API}/cycles/{cycle}/regenerate-bills", params={"charge_interest": "false"},
                       headers=h).status_code == 200
    db.expire_all()
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle), flat_id=flat.id).one()
    assert _interest_line(bill) is None
    assert _earlier(db, flat, cycle).arrears_interest_upto is None


def test_without_a_choice_interest_is_charged_as_before(client, db):
    society, flat, h, _admin = _arrears(client, db, "ic4")
    cycle = _cycle(client, h, society.id, name="Current")
    assert client.post(f"{API}/cycles/{cycle}/generate-bills", headers=h).status_code == 200
    db.expire_all()
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle), flat_id=flat.id).one()
    assert Decimal(_interest_line(bill).total) == Decimal("36.00")
    assert json.loads(bill.interest_working)[0]["interest"] == "36.00"
