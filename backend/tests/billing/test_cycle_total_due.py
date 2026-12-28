"""The cycle's bill list says what each flat owes in all: this bill plus its unpaid earlier issued bills."""
from datetime import timedelta
from uuid import UUID

from app.modules.billing.models.billing import MaintenanceBill
from tests.billing.test_maintenance_billing import _cycle, _generated_cycle

B = "/api/v1/billing"


def test_total_due_adds_the_earlier_unpaid_balance_once_it_is_issued(client, db):
    society, flat1, flat2, manager, resident, other, first = _generated_cycle(client, db, "due1")
    second = _cycle(client, manager["headers"], society.id, name="Nov 2030").json()["id"]
    assert client.post(f"{B}/cycles/{second}/generate-bills", headers=manager["headers"]).status_code == 200

    def due(cycle_id):
        rows = client.get(f"{B}/cycles/{cycle_id}/bills", headers=manager["headers"]).json()
        return {r["flat_id"]: (r["outstanding"], r["total_due"]) for r in rows}[str(flat1.id)]

    assert due(second) == ("2854.00", "2854.00")            # the first cycle is not issued yet: nothing is owed on it
    client.post(f"{B}/cycles/{first}/issue-all", headers=manager["headers"])
    assert due(second) == ("2854.00", "5708.00")            # live, though the second bill was made before the issue
    assert due(first) == ("2854.00", "2854.00")             # a later bill is not an arrear of an earlier one
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(first), flat_id=flat1.id).one()
    bill.outstanding = 854
    db.commit()
    assert due(second) == ("2854.00", "3708.00")            # a part payment lowers it at once


def test_a_past_period_billed_later_still_counts(client, db):
    """A quarter billed after the fact carries a later bill date than this month's bill."""
    society, flat1, flat2, manager, resident, other, first = _generated_cycle(client, db, "due2")
    second = _cycle(client, manager["headers"], society.id, name="Dec 2030").json()["id"]
    client.post(f"{B}/cycles/{second}/generate-bills", headers=manager["headers"])
    client.post(f"{B}/cycles/{first}/issue-all", headers=manager["headers"])
    old = db.query(MaintenanceBill).filter_by(cycle_id=UUID(first), flat_id=flat1.id).one()
    new = db.query(MaintenanceBill).filter_by(cycle_id=UUID(second), flat_id=flat1.id).one()
    old.bill_date = new.bill_date + timedelta(days=27)
    db.commit()
    rows = client.get(f"{B}/cycles/{second}/bills", headers=manager["headers"]).json()
    assert next(r for r in rows if r["id"] == str(new.id))["total_due"] == "5708.00"
    detail = client.get(f"{B}/bills/{new.id}", headers=manager["headers"]).json()
    assert detail["total_due"] == "5708.00"
