"""The dashboard's map of the society: every flat, wing by wing, with how its bill in the latest cycle stands."""
from tests.billing.test_advance_import import _post, _row
from tests.billing.test_maintenance_billing import _charge, _cycle, _rig
from tests.conftest import make_flat, make_user

B = "/api/v1/billing"


def _admin(db, society, tag):
    from tests.conftest import place_in
    a = make_user(db, f"map.{tag}@t.com", role="Society Admin")
    place_in(db, a, society)
    return a


def _map(client, admin, society):
    r = client.get(f"/api/v1/dashboard/society/{society.id}", headers=admin["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert "map" not in body["errors"]
    return body["map"]


def test_each_flat_shows_how_its_bill_stands_and_opens_it(client, db):
    society, flat1, flat2, manager, *_ = _rig(db, "fm1")
    from app.models.wing import Wing
    wing2 = Wing(society_id=society.id, name="Tower B", code="B")
    db.add(wing2); db.commit(); db.refresh(wing2)
    flat3 = make_flat(db, wing2.id, "201")                        # a flat with no advance and, below, a bill nobody paid
    admin, h = _admin(db, society, "fm1"), manager["headers"]
    assert _map(client, admin, society) is None                   # no cycle yet
    _post(client, h, [_row(2, "101", "6000"), _row(3, "102", "1000")], society=society)
    _charge(client, h, society.id, amount="2500.00")
    cycle_id = _cycle(client, h, society.id, name="September 2026").json()["id"]
    assert client.post(f"{B}/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    made = _map(client, admin, society)                           # made, not issued yet
    assert made["counts"]["not_issued"] == 3
    assert client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=h).status_code == 200

    m = _map(client, admin, society)
    assert m["cycle_name"] == "September 2026"
    assert [w["name"] for w in m["wings"]] == ["Tower A", "Tower B"]
    by_number = {f["number"]: f for w in m["wings"] for f in w["flats"]}
    assert by_number["101"]["status"] == "paid" and by_number["101"]["outstanding"] is None
    assert by_number["102"]["status"] == "partial" and by_number["102"]["outstanding"] == "1500.00"
    assert by_number["201"]["status"] == "unpaid" and by_number["201"]["outstanding"] == "2500.00"
    assert all(f["bill_id"] for f in by_number.values())          # tapping any of them opens its bill
    assert m["counts"] == {"paid": 1, "partial": 1, "unpaid": 1, "not_issued": 0, "none": 0}


def test_a_flat_is_judged_on_the_selected_cycles_own_bill(client, db):
    from decimal import Decimal
    from uuid import UUID
    from app.modules.billing.models.billing import MaintenanceBill
    society, flat1, flat2, manager, *_ = _rig(db, "fm2")
    admin, h = _admin(db, society, "fm2"), manager["headers"]
    _charge(client, h, society.id, amount="2500.00")
    from datetime import date, timedelta
    t = date.today()

    def cycle(name, start):
        return client.post(f"{B}/cycles", headers=h, json={
            "society_id": str(society.id), "name": name, "cycle_start": str(start),
            "cycle_end": str(start + timedelta(days=29)), "due_date": str(start + timedelta(days=10))}).json()["id"]
    first = cycle("August 2026", t - timedelta(days=60))
    assert client.post(f"{B}/cycles/{first}/generate-bills", headers=h).status_code == 200
    assert client.post(f"{B}/cycles/{first}/issue-all", headers=h).status_code == 200
    second = cycle("September 2026", t)
    assert client.post(f"{B}/cycles/{second}/generate-bills", headers=h).status_code == 200
    assert client.post(f"{B}/cycles/{second}/issue-all", headers=h).status_code == 200
    # Flat 101 has cleared both months (status never moved). Flat 102 cleared September but still owes August.
    for b in db.query(MaintenanceBill).filter(MaintenanceBill.flat_id == flat1.id).all():
        b.outstanding, b.paid_amount = Decimal("0.00"), b.total_amount
    for b in db.query(MaintenanceBill).filter(MaintenanceBill.flat_id == flat2.id, MaintenanceBill.cycle_id == UUID(second)).all():
        b.outstanding, b.paid_amount = Decimal("0.00"), b.total_amount
    db.commit()

    def flats(cycle_id=None):
        url = f"/api/v1/dashboard/society/{society.id}" + (f"?cycle_id={cycle_id}" if cycle_id else "")
        body = client.get(url, headers=admin["headers"]).json()
        assert "map" not in body["errors"]
        return body, {f["number"]: f for w in body["map"]["wings"] for f in w["flats"]}

    body, by_number = flats()                                     # the current cycle: its own bill only
    assert body["map"]["cycle_name"] == "September 2026" and body["selected_cycle_id"] == second
    assert by_number["101"]["status"] == "paid" and by_number["101"]["outstanding"] is None
    assert by_number["102"]["status"] == "paid"                   # the August arrears do not paint September
    body, by_number = flats(first)                                # pick August: 102 is shown as owing there
    assert body["map"]["cycle_name"] == "August 2026" and body["selected_cycle_id"] == first
    assert by_number["101"]["status"] == "paid"
    assert by_number["102"]["status"] == "unpaid" and by_number["102"]["outstanding"] == "2500.00"
    assert body["collection"]["cycle_name"] == "August 2026"
    assert [c["id"] for c in body["cycles"]] == [second, first]    # newest first
    assert [c["is_current"] for c in body["cycles"]] == [True, False]


def test_an_unknown_or_other_societys_cycle_is_a_404(client, db):
    from uuid import uuid4
    society, flat1, flat2, manager, *_ = _rig(db, "fm4")
    other, _f1, _f2, other_manager, *_ = _rig(db, "fm5")
    admin, h = _admin(db, society, "fm4"), other_manager["headers"]
    _charge(client, h, other.id, amount="2500.00")
    theirs = _cycle(client, h, other.id, name="Theirs").json()["id"]
    for cid in (str(uuid4()), theirs):
        r = client.get(f"/api/v1/dashboard/society/{society.id}?cycle_id={cid}", headers=admin["headers"])
        assert r.status_code == 404


def test_the_cycle_counts_a_bill_with_nothing_left_as_paid(client, db):
    from decimal import Decimal
    from uuid import UUID
    from app.modules.billing.models.billing import MaintenanceBill
    society, flat1, flat2, manager, *_ = _rig(db, "fm3")
    h = manager["headers"]
    _charge(client, h, society.id, amount="2500.00")
    cycle_id = _cycle(client, h, society.id, name="October 2026").json()["id"]
    assert client.post(f"{B}/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    assert client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=h).status_code == 200
    # Flat 1's bill is cleared by an advance but its status never moved off "issued".
    bill = db.query(MaintenanceBill).filter(MaintenanceBill.flat_id == flat1.id, MaintenanceBill.cycle_id == UUID(cycle_id)).one()
    bill.outstanding, bill.paid_amount = Decimal("0.00"), bill.total_amount
    db.commit()
    cycles = client.get(f"{B}/cycles/{society.id}", headers=h).json()
    row = next(c for c in cycles if c["id"] == cycle_id)
    assert row["paid_count"] == 1 and row["bills_count"] == 2
