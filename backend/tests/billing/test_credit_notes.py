"""Credit notes: a second person approves, the books are credited, and the flat's bills take it off — oldest unpaid
first, then the next one."""
from decimal import Decimal
from uuid import UUID

from app.models.resident import Resident
from app.modules.accounts.models.accounts import Voucher
from app.modules.billing.models.billing import CreditNote, MaintenanceBill
from app.modules.billing.services.advance_on_bill import advance_on_bill
from app.modules.billing.services.billing_service import BillingService
from tests.billing.test_maintenance_billing import _charge, _cycle, _rig
from tests.conftest import make_society, make_user, place_in

B = "/api/v1/billing"


def _admin(db, email, society):
    admin = make_user(db, email, role="Society Admin")
    place_in(db, admin, society)
    return admin


def _setup(client, db, tag, issue=True):
    society, flat, other, manager, *_ = _rig(db, tag)
    h = manager["headers"]
    _charge(client, h, society.id, amount="2500.00")
    admin = _admin(db, f"admin@cn{tag}.com", society)
    bill = _bill(client, db, h, society, flat, "First", issue)
    return society, flat, h, admin, bill


def _bill(client, db, h, society, flat, name, issue=True):
    cycle = _cycle(client, h, society.id, name=name).json()["id"]
    assert client.post(f"{B}/cycles/{cycle}/generate-bills", headers=h).status_code == 200
    if issue:
        assert client.post(f"{B}/cycles/{cycle}/issue-all", headers=h).status_code == 200
    db.expire_all()
    return db.query(MaintenanceBill).filter_by(flat_id=flat.id, cycle_id=UUID(cycle)).one()


def _creditable(client, h, society, flat):
    r = client.get(f"{B}/credit-notes/society/{society.id}/creditable?flat_id={flat.id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _raise(client, h, society, flat, amount="500.00"):
    row = _creditable(client, h, society, flat)[0]
    return client.post(f"{B}/credit-notes", headers=h, json={
        "society_id": str(society.id), "flat_id": str(flat.id), "head": row["head"], "ledger_id": row["ledger_id"],
        "amount": amount, "reason": "Parking charged by mistake"})


def _approve(client, who, note):
    return client.post(f"{B}/credit-notes/{note['id']}/approve", headers=who["headers"])


def _fresh(db, bill):
    db.expire_all()
    return db.get(MaintenanceBill, bill.id)


def test_nothing_changes_until_a_second_person_approves(client, db):
    society, flat, h, admin, bill = _setup(client, db, "a1")
    note = _raise(client, admin["headers"], society, flat)
    assert note.status_code == 201, note.text
    note = note.json()
    assert (note["number"], note["status"], note["can_approve"]) == ("CN-0001", "pending", False)
    assert _fresh(db, bill).outstanding == Decimal("2500.00")
    # the person who raised it can't approve it, and a manager can't approve at all
    assert _approve(client, admin, note).status_code == 403
    assert client.post(f"{B}/credit-notes/{note['id']}/approve", headers=h).status_code == 403

    second = _admin(db, "second@cna1.com", society)
    done = _approve(client, second, note)
    assert done.status_code == 200, done.text
    assert done.json()["adjusted"] == "500.00" and done.json()["remaining"] == "0.00"
    assert done.json()["adjustments"][0]["invoice_number"] == bill.invoice_number
    assert _fresh(db, bill).outstanding == Decimal("2000.00")
    voucher = db.query(Voucher).filter_by(source_type="credit_note", source_id=UUID(note["id"])).one()
    assert sum(e.debit for e in voucher.entries) == sum(e.credit for e in voucher.entries) == Decimal("500.00")
    assert [e.flat_id for e in voucher.entries if e.credit] == [flat.id]
    assert _approve(client, second, note).status_code == 409


def test_it_cannot_be_more_than_was_billed(client, db):
    society, flat, h, _admin, _bill_ = _setup(client, db, "a2")
    assert _raise(client, h, society, flat, "2500.01").status_code == 422
    assert _raise(client, h, society, flat, "2000.00").status_code == 201
    assert _creditable(client, h, society, flat)[0]["available"] == "500.00"   # a waiting one counts too
    assert _raise(client, h, society, flat, "600.00").status_code == 422


def test_what_the_open_bill_does_not_take_goes_to_the_next_bill(client, db):
    society, flat, h, admin, first = _setup(client, db, "a3", issue=False)
    cycle = first.cycle_id
    assert client.post(f"{B}/cycles/{cycle}/issue-all", headers=h).status_code == 200
    # pay most of the first bill so that only 200 is left on it
    r = client.post(f"{B}/payments", headers=h, json={
        "bill_id": str(first.id), "society_id": str(society.id), "flat_id": str(flat.id), "amount": "2300.00",
        "payment_mode": "cash", "payment_date": first.bill_date.isoformat()})
    assert r.status_code in (200, 201), r.text
    note = _raise(client, h, society, flat, "500.00").json()
    assert _approve(client, admin, note).json()["remaining"] == "300.00"
    assert _fresh(db, first).outstanding == Decimal("0.00")

    second = _bill(client, db, h, society, flat, "Second", issue=False)
    projected = advance_on_bill(db, second)
    assert projected.projected and projected.amount == Decimal("300.00")
    assert client.post(f"{B}/cycles/{second.cycle_id}/issue-all", headers=h).status_code == 200
    assert _fresh(db, second).outstanding == Decimal("2200.00")

    seen = client.get(f"{B}/bills/{second.id}", headers=h).json()
    rows = {r["label"]: Decimal(r["amount"]) for r in seen["summary"]["rows"]}
    assert rows[f"Less: Credit Note CN-0001 ({note['head']})"] == Decimal("-300.00")
    assert Decimal(seen["summary"]["payable"]) == Decimal("2200.00") and seen["advance"] is None
    assert seen["developer_advance"]["amount_paid_to_society"] == "0.00"

    from app.modules.billing.services.bill_pdf import generate_maintenance_bill_pdf
    service = BillingService(db)
    bill = _fresh(db, second)
    pdf = generate_maintenance_bill_pdf(bill, service.get_maintenance_settings(society.id), compress=False,
                                        **service._bill_print_context(bill))
    assert b"Credit Note CN-0001" in pdf and b"Advance adjusted in this bill" not in pdf


def test_cancelling_the_bill_or_the_note_puts_things_back(client, db):
    society, flat, h, admin, bill = _setup(client, db, "a4")
    note = _raise(client, h, society, flat).json()
    assert _approve(client, admin, note).status_code == 200
    r = client.post(f"{B}/bills/{bill.id}/cancel", headers=admin["headers"], json={"reason": "wrong rate"})
    assert r.status_code == 200, r.text
    back = client.get(f"{B}/credit-notes/society/{society.id}", headers=h).json()[0]
    assert back["remaining"] == "500.00" and back["adjustments"] == []

    nxt = _bill(client, db, h, society, flat, "Again")
    assert nxt.outstanding == Decimal("2000.00")
    r = client.post(f"{B}/credit-notes/{note['id']}/cancel", headers=admin["headers"], json={"reason": "raised twice"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled" and r.json()["remaining"] == "0.00"
    assert _fresh(db, nxt).outstanding == Decimal("2500.00")
    assert db.query(Voucher).filter_by(source_type="credit_note", is_cancelled=False).count() == 0


def test_a_rejected_one_does_nothing(client, db):
    society, flat, h, admin, bill = _setup(client, db, "a5")
    note = _raise(client, h, society, flat).json()
    r = client.post(f"{B}/credit-notes/{note['id']}/reject", headers=admin["headers"], json={"reason": "not agreed"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert _fresh(db, bill).outstanding == Decimal("2500.00")
    assert _creditable(client, h, society, flat)[0]["available"] == "2500.00"


def test_not_for_your_own_flat_and_not_across_societies(client, db):
    society, flat, h, admin, _bill_ = _setup(client, db, "a6")
    note = _raise(client, h, society, flat).json()
    db.add(Resident(flat_id=flat.id, user_id=admin["user"].id, full_name="Admin at home",
                    resident_type="owner", is_active=True))
    db.commit()
    refused = _approve(client, admin, note)
    assert refused.status_code == 403 and "own flat" in refused.json()["detail"]

    elsewhere = make_society(db, "Elsewhere CN")
    stranger = _admin(db, "admin@elsewherecn.com", elsewhere)
    assert _approve(client, stranger, note).status_code == 404
    assert client.get(f"{B}/credit-notes/society/{society.id}", headers=stranger["headers"]).status_code in (403, 404)
    assert db.query(CreditNote).one().status == "pending"


def test_the_statement_for_a_past_date_counts_it(client, db):
    from datetime import timedelta
    from app.modules.accounts.services.member_ar import MemberARService
    society, flat, h, admin, bill = _setup(client, db, "a7")
    note = _raise(client, h, society, flat).json()
    assert _approve(client, admin, note).status_code == 200
    db.expire_all()
    later = _fresh(db, bill).bill_date + timedelta(days=400)
    service = MemberARService(db)
    assert service._credit_notes_on(society.id, [bill.id], later) == {bill.id: Decimal("500.00")}
