"""Making a cycle's bills for chosen flats (one, several, or every flat with no bill yet), and deleting a cycle's
bills that were never issued (the cycle stays so its bills can be made again)."""
from datetime import date, timedelta
from io import BytesIO

from openpyxl import load_workbook
from decimal import Decimal
from uuid import UUID

from app.models.flat import Flat
from app.modules.billing.models.billing import DueTracker, MaintenanceBill
from tests.billing.test_budget_suggestions import _bill
from tests.conftest import make_society, make_user, place_in
from tests.billing.test_period_expense_billing import _setup

B = "/api/v1/billing"
D = Decimal


def _flat_ids(db, society):
    return {f.flat_number: f.id for f in db.query(Flat).filter(Flat.wing.has(society_id=society.id))}


def _live(db, cycle_id):
    return {b.flat.flat_number: b for b in db.query(MaintenanceBill).filter(
        MaintenanceBill.cycle_id == UUID(cycle_id), MaintenanceBill.bill_status != "cancelled")}


def _gen(client, h, cycle_id, body=None):
    return client.post(f"{B}/cycles/{cycle_id}/generate-selected", json=body or {}, headers=h)


def test_one_flat_only_is_billed_and_the_others_are_left_alone(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf1")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    ids = _flat_ids(db, society)
    r = _gen(client, manager, cycle_id, {"flat_ids": [str(ids["101"])]})
    assert r.status_code == 200, r.text
    assert r.json()["bills_generated"] == 1 and r.json()["flat_ids"] == [str(ids["101"])]
    db.expire_all()
    assert set(_live(db, cycle_id)) == {"101"}


def test_several_flats_then_the_rest_with_no_list_and_no_flat_is_made_twice(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf2")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    ids = _flat_ids(db, society)
    assert _gen(client, manager, cycle_id, {"flat_ids": [str(ids["101"]), str(ids["102"])]}).status_code == 200

    again = _gen(client, manager, cycle_id, {"flat_ids": [str(ids["102"]), str(ids["201"])]})
    assert again.status_code == 409 and "102" in again.json()["detail"]
    db.expire_all()
    assert set(_live(db, cycle_id)) == {"101", "102"}                 # the refused request changed nothing

    rest = _gen(client, manager, cycle_id)                             # no list: every flat with no bill yet
    assert rest.status_code == 200, rest.text
    assert rest.json()["bills_generated"] == 1
    db.expire_all()
    assert set(_live(db, cycle_id)) == {"101", "102", "201"}
    assert _gen(client, manager, cycle_id).status_code == 409          # all of them have a bill now


def test_an_empty_list_or_a_flat_of_another_society_is_refused(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf3")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    assert _gen(client, manager, cycle_id, {"flat_ids": []}).status_code == 422
    from uuid import uuid4
    assert _gen(client, manager, cycle_id, {"flat_ids": [str(uuid4())]}).status_code == 422


def test_deleting_unissued_bills_keeps_the_cycle_and_undoes_the_dues(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf4")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    assert _gen(client, manager, cycle_id).status_code == 200
    r = client.post(f"{B}/cycles/{cycle_id}/delete-bills", headers=manager)
    assert r.status_code == 200, r.text
    assert r.json()["bills_removed"] == 3
    db.expire_all()
    assert _live(db, cycle_id) == {}
    trackers = db.query(DueTracker).filter(DueTracker.flat_id.in_(_flat_ids(db, society).values())).all()
    assert trackers and all(t.total_billed == 0 and t.outstanding == 0 for t in trackers)
    assert client.get(f"{B}/cycles/detail/{cycle_id}", headers=manager).status_code == 200   # the cycle stays
    assert _gen(client, manager, cycle_id).status_code == 200          # and its bills can be made again


def test_deleting_is_refused_once_a_bill_is_issued_and_nothing_is_deleted(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf5")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    assert _gen(client, manager, cycle_id).status_code == 200
    bill = _live(db, cycle_id)["201"]
    assert client.post(f"{B}/bills/{bill.id}/issue", headers=manager).status_code == 200
    r = client.post(f"{B}/cycles/{cycle_id}/delete-bills", headers=manager)
    assert r.status_code == 409 and "issued" in r.json()["detail"]
    db.expire_all()
    assert set(_live(db, cycle_id)) == {"101", "102", "201"}


def test_deleting_a_cycle_with_no_bills_says_so(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf6")
    r = client.post(f"{B}/cycles/{cycle_id}/delete-bills", headers=manager)
    assert r.status_code == 409 and "no bills" in r.json()["detail"]


def test_bills_made_in_batches_get_the_same_shares_as_one_full_generation(client, db):
    """The expense is shared over the whole cycle, so two batches give each flat what one generation would have."""
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf7")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    ids = _flat_ids(db, society)
    assert _gen(client, manager, cycle_id, {"flat_ids": [str(ids["201"])]}).status_code == 200
    assert _gen(client, manager, cycle_id, {"flat_ids": [str(ids["101"]), str(ids["102"])]}).status_code == 200
    db.expire_all()
    got = {k: sum(li.amount for li in b.line_items if li.description == head["name"])
           for k, b in _live(db, cycle_id).items()}
    assert got == {"101": D("1000.00"), "102": D("1000.00"), "201": D("2000.00")}


def test_preview_of_a_partly_billed_cycle_shows_what_the_remaining_flats_will_get(client, db):
    """The app lists the flats with no bill from the preview: their amounts and interest must be what they will get."""
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf8")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    ids = _flat_ids(db, society)
    assert _gen(client, manager, cycle_id, {"flat_ids": [str(ids["101"]), str(ids["102"])]}).status_code == 200
    preview = client.get(f"{B}/cycles/{cycle_id}/preview", headers=manager).json()
    left = next(f for f in preview["flats"] if f["flat_id"] == str(ids["201"]))
    assert D(left["interest"]) == 0
    assert _gen(client, manager, cycle_id, {"flat_ids": [str(ids["201"])]}).status_code == 200
    db.expire_all()
    assert _live(db, cycle_id)["201"].total_amount == D(left["total"])


def test_a_chosen_bill_date_is_put_on_the_bills_whichever_way_they_are_made(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf9")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    ids = _flat_ids(db, society)
    chosen = date.today()
    assert _gen(client, manager, cycle_id, {"flat_ids": [str(ids["101"])], "bill_date": str(chosen)}).status_code == 200
    db.expire_all()
    assert _live(db, cycle_id)["101"].bill_date == chosen
    r = client.post(f"{B}/cycles/{cycle_id}/regenerate-bills?bill_date={chosen}", headers=manager)
    assert r.status_code == 200, r.text
    assert client.post(f"{B}/cycles/{cycle_id}/delete-bills", headers=manager).status_code == 200
    assert client.post(f"{B}/cycles/{cycle_id}/generate-bills?bill_date={chosen}", headers=manager).status_code == 200
    db.expire_all()
    assert {b.bill_date for b in _live(db, cycle_id).values()} == {chosen}


def test_a_bill_date_in_the_future_or_after_the_due_date_is_refused(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf10")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    r = client.post(f"{B}/cycles/{cycle_id}/generate-bills?bill_date={date.today() + timedelta(days=2)}",
                    headers=manager)
    assert r.status_code == 422 and "later than today" in r.json()["detail"]
    due = date.fromisoformat(client.get(f"{B}/cycles/detail/{cycle_id}", headers=manager).json()["due_date"])
    early = min(due, date.today()) - timedelta(days=1)
    assert client.patch(f"{B}/cycles/{cycle_id}/due-date", json={"due_date": str(early)}, headers=manager).status_code == 200
    r = _gen(client, manager, cycle_id, {"bill_date": str(date.today())})
    assert r.status_code == 422 and "after the due date" in r.json()["detail"]
    db.expire_all()
    assert _live(db, cycle_id) == {}


def test_the_cycles_bills_download_as_excel(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf11")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    assert _gen(client, manager, cycle_id, {}).status_code == 200
    r = client.get(f"{B}/cycles/{cycle_id}/bills.xlsx", headers=manager)
    assert r.status_code == 200, r.text
    rows = [list(x) for x in load_workbook(BytesIO(r.content)).active.iter_rows(values_only=True)]
    assert rows[0] == ["Cycle Name", "Flat No", "Resident Name", "Total", "Paid", "Outstanding"]
    db.expire_all()
    bills = _live(db, cycle_id)
    body = rows[1:-1]
    assert [r_[1].split()[-1] for r_ in body] == sorted(bills)
    for row in body:
        b = bills[row[1].split()[-1]]
        assert (row[3], row[4], row[5]) == (float(b.total_amount), float(b.paid_amount), float(b.outstanding))
        assert row[2]
    assert rows[-1][0] == "Total" and rows[-1][3] == sum(row[3] for row in body)


def test_the_excel_download_is_for_managers_of_that_society(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bf12")
    elsewhere = make_society(db, "Elsewhere bf13")
    other = make_user(db, "mgr@elsewhere-bf13.com", role="Manager")
    place_in(db, other, elsewhere)
    assert client.get(f"{B}/cycles/{cycle_id}/bills.xlsx").status_code in (401, 403)
    assert client.get(f"{B}/cycles/{cycle_id}/bills.xlsx", headers=other["headers"]).status_code == 403


def test_issuing_one_wing_leaves_the_other_wings_bills_unissued(client, db):
    society, admin, manager, head, cycle_id, *_ = _setup(client, db, "bfw")
    _bill(client, admin, society.id, "housekeeping", "4000.00", date.today())
    assert _gen(client, manager, cycle_id).status_code == 200
    db.expire_all()
    wing_id = _live(db, cycle_id)["101"].flat.wing_id
    from uuid import uuid4
    none = client.post(f"{B}/cycles/{cycle_id}/issue-all?wing_id={uuid4()}", headers=manager)
    assert none.status_code == 409                                      # no bill of such a wing
    r = client.post(f"{B}/cycles/{cycle_id}/issue-all?wing_id={wing_id}", headers=manager)
    assert r.status_code == 200, r.text
    db.expire_all()
    bills = _live(db, cycle_id).values()
    mine = [b for b in bills if b.flat.wing_id == wing_id]
    assert r.json()["bills_issued"] == len(mine) > 0
    assert all(b.bill_status == "issued" for b in mine)
    assert all(b.bill_status == "generated" for b in bills if b.flat.wing_id != wing_id)
