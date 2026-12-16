"""Issuing a bill is idempotent and safe, a bulk issue is checked before it starts, and nothing is posted to a closed ledger.

The overlapping-request race itself is in test_issue_concurrency_pg.py (a real PostgreSQL); the cases here are the
rules around it: what a second issue does, what Issue All reports, and what a closed ledger stops.
"""
from datetime import date
from decimal import Decimal as D
from uuid import UUID

import pytest

from app.models.audit_log import AuditLog
from app.models.notification import Notification
from app.models.resident import Resident
from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from app.modules.accounts.services.accounts_service import AccountsService, Line
from app.modules.accounts.services.postings import AccountPostings
from app.modules.billing.models.billing import (
    BillStatus, InvoiceLineItem, MaintenanceBill, MaintenanceChargeConfig, MaintenanceElement,
)
from app.modules.billing.services.billing_service import BillingService
from tests.billing.test_fund_accounting import A, B, Soc
from tests.conftest import make_user, place_in

TODAY = date.today()


class Rig(Soc):
    """A society whose first flat has a resident with an app login (so notices are sent)."""

    def __init__(self, client, db, tag, flats=2):
        super().__init__(client, db, tag, flats)
        res = make_user(db, f"res@issue{tag}.test", role="Resident")
        place_in(db, res, self.society)
        db.add(Resident(full_name="Asha Rao", flat_id=self.flats[0].id, user_id=res["user"].id, is_primary=True))
        db.commit()
        self.resident_id = res["user"].id

    def fresh(self, cycle_id=None):
        self.db.expire_all()
        q = self.db.query(MaintenanceBill).filter_by(society_id=self.society.id)
        if cycle_id:
            q = q.filter_by(cycle_id=UUID(cycle_id))
        return sorted(q.all(), key=lambda b: str(b.flat_id) != str(self.flats[0].id))

    def bill(self, cycle_id, i=0):
        return self.fresh(cycle_id)[i]

    def issue_all(self, cycle_id):
        return self.client.post(f"{B}/cycles/{cycle_id}/issue-all", headers=self.h)

    def issue(self, bill):
        return self.client.post(f"{B}/bills/{bill.id}/issue", headers=self.h)

    def voucher_count(self, bill):
        self.db.expire_all()
        return self.db.query(Voucher).filter_by(source_type="maintenance_bill", source_id=bill.id,
                                                is_cancelled=False).count()

    def notices(self, bill):
        return self.db.query(Notification).filter_by(entity_id=str(bill.id)).count()

    def issue_events(self, bill):
        return self.db.query(AuditLog).filter(AuditLog.entity_id == str(bill.id),
                                              AuditLog.new_values["status"].as_string() == "issued").count()

    def pay(self, bill, amount):
        r = self.client.post(f"{B}/payments", headers=self.h, json={
            "bill_id": str(bill.id), "amount": str(amount), "payment_date": str(TODAY), "payment_mode": "cash"})
        assert r.status_code == 201, r.text

    def close(self, ledger_id, closed=True):
        acc = self.db.get(Account, UUID(ledger_id))
        acc.is_active = not closed
        self.db.commit()

    def sync(self):
        return AccountPostings(self.db).sync_society(self.society.id)

    def pending(self):
        postings = AccountPostings(self.db)
        return postings.pending_count(self.society.id), postings.pending_documents(self.society.id)


def _generated(tag, client, db, flats=2, extra_fund=False):
    s = Rig(client, db, tag, flats).maintenance()
    fund = s.ledger("Sinking Fund")
    if extra_fund:
        assert s.extra(flat=0, title="Terrace repairs", credit_ledger_id=fund).status_code == 201
    cycle = s.cycle("Issue safety")
    assert s.generate(cycle).status_code == 200
    return s, cycle, fund


# ── issuing twice ─────────────────────────────────────────────────────────────
def test_issuing_the_same_bill_twice_is_refused_and_leaves_one_voucher_one_notice_one_audit_entry(client, db):
    s, cycle, _ = _generated("i1", client, db)
    bill = s.bill(cycle)
    assert s.issue(bill).status_code == 200
    again = s.issue(bill)
    assert again.status_code == 409 and "already issued" in again.json()["detail"]
    assert s.bill(cycle).bill_status == BillStatus.ISSUED
    assert (s.voucher_count(bill), s.notices(bill), s.issue_events(bill)) == (1, 1, 1)


def test_a_paid_bill_is_never_issued_again_or_downgraded(client, db):
    s, cycle, _ = _generated("i2", client, db)
    assert s.issue_all(cycle).status_code == 200
    bill = s.bill(cycle)
    s.pay(bill, bill.total_amount)
    assert s.bill(cycle).bill_status == BillStatus.PAID
    r = s.issue(bill)
    assert r.status_code == 409 and "already paid" in r.json()["detail"]
    after = s.bill(cycle)
    assert after.bill_status == BillStatus.PAID and after.outstanding == 0 and after.paid_amount == after.total_amount
    assert (s.voucher_count(bill), s.issue_events(bill)) == (1, 1)


def test_a_part_paid_bill_is_never_issued_again_or_downgraded(client, db):
    s, cycle, _ = _generated("i3", client, db)
    assert s.issue_all(cycle).status_code == 200
    bill = s.bill(cycle)
    s.pay(bill, D("400.00"))
    r = s.issue(bill)
    assert r.status_code == 409 and "part paid" in r.json()["detail"]
    after = s.bill(cycle)
    assert after.bill_status == BillStatus.PARTIALLY_PAID and after.paid_amount == D("400.00")
    assert s.voucher_count(bill) == 1


def test_issue_all_twice_changes_nothing_the_second_time(client, db):
    s, cycle, _ = _generated("i4", client, db)
    first = s.issue_all(cycle)
    assert first.status_code == 200
    body = first.json()
    assert body["bills_issued"] == 2 and body["complete"] is True and {r["outcome"] for r in body["results"]} == {"issued"}
    before = [(b.id, b.bill_status, b.issued_at) for b in s.fresh(cycle)]
    second = s.issue_all(cycle)
    assert second.status_code == 409 and "No generated bills left" in second.json()["detail"]
    assert [(b.id, b.bill_status, b.issued_at) for b in s.fresh(cycle)] == before
    for b in s.fresh(cycle):
        assert (s.voucher_count(b), s.issue_events(b)) == (1, 1)
    assert s.notices(s.bill(cycle)) == 1


def test_a_bill_settled_by_another_request_after_the_check_is_reported_and_left_alone(client, db, monkeypatch):
    """What the second of two overlapping Issue All runs sees: by the time it reaches a bill, the first has issued it
    and a payment has settled it. (The real overlap, on PostgreSQL, is test_issue_concurrency_pg.py.)"""
    s, cycle, _ = _generated("i5", client, db)
    target = s.bill(cycle)
    real = BillingService._lock_bill

    def settled_meanwhile(self, bill_id):
        if bill_id == target.id and target.bill_status == BillStatus.GENERATED:
            row = self.db.get(MaintenanceBill, bill_id)
            row.bill_status, row.issued_at = BillStatus.PAID, None
            row.paid_amount, row.outstanding = row.total_amount, D("0.00")
            self.db.flush()
        return real(self, bill_id)

    monkeypatch.setattr(BillingService, "_lock_bill", settled_meanwhile)
    r = s.issue_all(cycle)
    assert r.status_code == 200, r.text
    body = r.json()
    outcome = {x["invoice_number"]: x["outcome"] for x in body["results"]}
    assert outcome[target.invoice_number] == "already_paid" and sorted(outcome.values()) == ["already_paid", "issued"]
    assert (body["issued"], body["already_paid"], body["complete"]) == (1, 1, True)
    kept = s.fresh(cycle)[0]
    assert kept.id == target.id and kept.bill_status == BillStatus.PAID and kept.paid_amount == kept.total_amount
    assert (s.voucher_count(target), s.notices(target), s.issue_events(target)) == (0, 0, 0)


# ── bulk issue: check everything first, report each bill ─────────────────────
def test_issue_all_checks_every_bill_first_and_issues_none_when_one_cannot_be_issued(client, db):
    s, cycle, fund = _generated("b1", client, db, extra_fund=True)
    s.close(fund)
    r = s.issue_all(cycle)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail.startswith("Nothing was issued: 1 of 2 bills") and "closed" in detail
    assert s.bill(cycle).invoice_number in detail and s.fresh(cycle)[1].invoice_number not in detail
    assert {b.bill_status for b in s.fresh(cycle)} == {BillStatus.GENERATED}
    assert db.query(Voucher).filter_by(society_id=s.society.id, source_type="maintenance_bill").count() == 0
    assert db.query(Notification).filter(Notification.user_id == s.resident_id,
                                         Notification.title.like("Maintenance Bill Issued%")).count() == 0
    s.close(fund, closed=False)                                  # reopening the ledger lets the same run go through
    ok = s.issue_all(cycle)
    assert ok.status_code == 200 and ok.json()["bills_issued"] == 2
    assert s.net_credit(fund) == D("500.00")


def test_issue_all_names_every_invalid_bill_and_a_bill_that_never_said_where_its_money_goes(client, db):
    s, cycle, fund = _generated("b2", client, db, flats=3, extra_fund=True)
    s.close(fund)
    legacy = s.fresh(cycle)[2]
    line = db.query(InvoiceLineItem).filter_by(bill_id=legacy.id).first()
    line.charge_config_id = line.flat_charge_id = line.credit_ledger_id = None
    line.description = "Sinking fund contribution"
    db.commit()
    r = s.issue_all(cycle)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail.startswith("Nothing was issued: 2 of 3 bills")
    assert s.bill(cycle).invoice_number in detail and legacy.invoice_number in detail
    assert "fund and income ledgers" in detail
    assert {b.bill_status for b in s.fresh(cycle)} == {BillStatus.GENERATED}
    assert db.query(Voucher).filter_by(society_id=s.society.id, source_type="maintenance_bill").count() == 0


def test_an_unexpected_failure_part_way_reports_each_bill_and_keeps_what_was_issued(client, db, monkeypatch):
    s, cycle, _ = _generated("b3", client, db, flats=3)
    from app.modules.billing.services.allocations import PaymentAllocator
    real, calls = PaymentAllocator.apply_credit, []

    def flaky(self, flat_id, user):
        calls.append(flat_id)
        if len(calls) == 2:
            raise RuntimeError("database went away")
        return real(self, flat_id, user)

    monkeypatch.setattr(PaymentAllocator, "apply_credit", flaky)
    r = s.issue_all(cycle)
    assert r.status_code == 200
    body = r.json()
    assert (body["issued"], body["failed"], body["not_attempted"], body["complete"]) == (1, 1, 1, False)
    assert [x["outcome"] for x in body["results"]] == ["issued", "failed", "not_attempted"]
    assert "database went away" in body["results"][1]["reason"] and "did not finish" in body["message"]
    by_id = {str(b.id): b for b in s.fresh(cycle)}
    states = [by_id[x["bill_id"]].bill_status for x in body["results"]]
    assert states == [BillStatus.ISSUED, BillStatus.GENERATED, BillStatus.GENERATED]
    assert [s.voucher_count(by_id[x["bill_id"]]) for x in body["results"]] == [1, 0, 0]
    monkeypatch.setattr(PaymentAllocator, "apply_credit", real)
    again = s.issue_all(cycle)                                   # run again: only the rest is issued
    assert again.status_code == 200 and again.json()["bills_issued"] == 2
    assert all(s.voucher_count(b) == 1 and s.issue_events(b) == 1 for b in s.fresh(cycle))


# ── closed ledgers ────────────────────────────────────────────────────────────
def test_a_single_issue_refuses_a_saved_ledger_that_was_closed_and_does_not_post_elsewhere(client, db):
    s, cycle, fund = _generated("c1", client, db, extra_fund=True)
    bill = s.bill(cycle)
    s.close(fund)
    r = s.issue(bill)
    assert r.status_code == 422 and "closed" in r.json()["detail"] and "Sinking Fund" in r.json()["detail"]
    assert s.bill(cycle).bill_status == BillStatus.GENERATED and s.voucher_count(bill) == 0
    assert (s.notices(bill), s.issue_events(bill)) == (0, 0)
    assert db.query(Voucher).filter_by(society_id=s.society.id, source_type="maintenance_bill").count() == 0
    s.close(fund, closed=False)
    assert s.issue(bill).status_code == 200
    assert s.net_credit(fund) == D("500.00") and s.voucher_count(bill) == 1


def _issued_without_entry(s, cycle):
    """Issued bills whose entry is not in the books (as after a failed posting)."""
    for b in s.fresh(cycle):
        b.bill_status, b.issued_at = BillStatus.ISSUED, __import__("datetime").datetime.utcnow()
    s.db.commit()


def test_sync_refuses_a_closed_ledger_is_repeatable_and_posts_once_when_it_is_reopened(client, db):
    s, cycle, fund = _generated("c2", client, db, extra_fund=True)
    _issued_without_entry(s, cycle)
    s.close(fund)
    counts = s.sync()
    assert counts["failed"] == 1 and "closed" in counts["errors"][0]["message"]
    posted = db.query(Voucher).filter_by(society_id=s.society.id, source_type="maintenance_bill", is_cancelled=False).count()
    assert posted == 1                                            # the other bill had no closed ledger
    n, docs = s.pending()
    assert n == len(docs) == 1 and docs[0]["why"].startswith("Issued, but not in the books") and "closed" in docs[0]["why"]
    s.sync(); s.sync()                                            # repeating changes nothing
    assert db.query(Voucher).filter_by(society_id=s.society.id, source_type="maintenance_bill", is_cancelled=False).count() == 1
    assert s.net_credit(fund) == 0                                # and never went to the standard ledger instead
    s.close(fund, closed=False)
    assert s.sync()["failed"] == 0
    s.sync()
    assert db.query(Voucher).filter_by(society_id=s.society.id, source_type="maintenance_bill", is_cancelled=False).count() == 2
    assert s.net_credit(fund) == D("500.00") and s.pending() == (0, [])
    s.assert_every_voucher_balances()


def test_a_charge_head_whose_ledger_was_closed_is_not_silently_posted_to_the_standard_ledger(client, db):
    s = Rig(client, db, "c3", 1).maintenance()
    chosen, standard = s.ledger("Sinking Fund"), s.ledger("Reserve Fund")
    element = db.get(MaintenanceElement, UUID(s.element("contingency_fund")["id"]))
    s.head("Repairs", "300.00", element_id=str(element.id), basis="fixed")
    element.credit_ledger_id = UUID(chosen)                      # the society's own choice, not the standard ledger
    db.commit()
    cycle = s.cycle("Element ledger")
    assert s.generate(cycle).status_code == 200
    for li in db.query(InvoiceLineItem).filter_by(bill_id=s.bill(cycle).id):
        li.credit_ledger_id = None                                # an older line: the element's ledger decides
    db.commit()
    _issued_without_entry(s, cycle)
    s.close(chosen)
    counts = s.sync()
    assert counts["failed"] == 1 and "closed" in counts["errors"][0]["message"]
    assert db.query(Voucher).filter_by(society_id=s.society.id, source_type="maintenance_bill").count() == 0
    assert s.net_credit(standard) == 0                           # nothing went to the standard ledger instead
    s.close(chosen, closed=False)
    assert s.sync()["failed"] == 0 and s.net_credit(chosen) == D("300.00") and s.net_credit(standard) == 0


def test_a_voucher_is_refused_on_a_closed_ledger_but_its_reversal_is_not(client, db):
    s, cycle, fund = _generated("c4", client, db, flats=1)
    accounts = AccountsService(db)
    sid = s.society.id
    bank = accounts.system_account(sid, "bank")
    target = db.get(Account, UUID(fund))
    target.is_active = False
    db.commit()
    with pytest.raises(Exception) as e:
        accounts.build_voucher(sid, "journal", TODAY, [Line(bank, debit=D("10")), Line(target, credit=D("10"))])
    assert "closed" in str(e.value.detail)
    # the mirror image that undoes an earlier voucher may touch it: the original entry is already there
    original = accounts.build_voucher(sid, "journal", TODAY, [Line(bank, debit=D("10")), Line(accounts.system_account(sid, "cash"), credit=D("10"))])
    reversal = accounts.build_voucher(sid, "journal", TODAY, [Line(target, debit=D("10")), Line(bank, credit=D("10"))],
                                      reversal_of_id=original.id)
    assert reversal.id is not None


def test_cancelling_an_issued_bill_still_works_after_its_ledger_was_closed(client, db):
    s, cycle, fund = _generated("c5", client, db, extra_fund=True)
    assert s.issue_all(cycle).status_code == 200
    bill = s.bill(cycle)
    s.close(fund)
    r = client.post(f"{B}/bills/{bill.id}/cancel", headers=s.h, json={"reason": "Flat vacant"})
    assert r.status_code == 200, r.text
    assert s.bill(cycle).bill_status == BillStatus.CANCELLED and s.voucher_count(bill) == 0
    assert s.net_credit(fund) == 0
    s.assert_every_voucher_balances()


def test_generating_or_regenerating_bills_needs_a_ledger_that_is_open(client, db):
    s, cycle, fund = _generated("c6", client, db, extra_fund=True)
    s.close(fund)
    r = client.post(f"{B}/cycles/{cycle}/regenerate-bills", headers=s.h)
    assert r.status_code == 422 and "closed" in r.json()["detail"]
    assert len(s.fresh(cycle)) == 2                               # the bills that were there stay
    s.close(fund, closed=False)
    assert client.post(f"{B}/cycles/{cycle}/regenerate-bills", headers=s.h).status_code == 200
    line, = [li for li in s.lines(cycle).values() if li.flat_charge_id]
    assert str(line.credit_ledger_id) == fund


# ── pending bills on the Accounts screen ─────────────────────────────────────
def _paid_before_issue_with_an_unclassified_line(client, db, tag):
    """A bill made before lines carried their ledger, paid while still only generated: its 'Contribution fund' line is
    on a hand-typed head that nobody classified."""
    from tests.billing.test_maintenance_billing import _charge
    s = Rig(client, db, tag, 1)
    head = _charge(client, s.admin, s.sid, name="Contribution fund", amount="700.00", charge_type="other",
                   credit_ledger_id=s.ledger("Other Charges Recovered"))
    assert head.status_code == 201, head.text
    cycle = s.cycle("Legacy")
    assert s.generate(cycle).status_code == 200
    bill = s.bill(cycle)
    s.pay(bill, bill.total_amount)
    head = db.get(MaintenanceChargeConfig, UUID(head.json()["id"]))
    for li in db.query(InvoiceLineItem).filter_by(bill_id=bill.id, description="Contribution fund"):
        li.charge_config_id = li.credit_ledger_id = None
    head.credit_ledger_id = None
    db.commit()
    return s, cycle, bill, head


def test_a_bill_paid_before_it_was_issued_is_not_called_issued_and_says_why_it_is_not_in_the_books(client, db):
    s, cycle, bill, head = _paid_before_issue_with_an_unclassified_line(client, db, "p1")
    paid = s.bill(cycle)
    assert paid.bill_status == BillStatus.PAID and paid.issued_at is None

    counts = s.sync()
    assert counts["failed"] == 1 and "funds or income" in counts["errors"][0]["message"]
    n, docs = s.pending()
    assert n == len(docs) == 1
    why = docs[0]["why"]
    assert "Issued, but" not in why and why.startswith("Paid before it was issued") and "funds or income" in why
    s.sync(); s.sync()
    assert s.voucher_count(bill) == 0 and s.pending()[0] == 1     # repeating does not post it, or duplicate anything


def test_choosing_the_ledger_the_line_already_posts_to_clears_the_pending_bill_once(client, db):
    """The recovery the Phase 1 report documents: confirm the ledger on the charge head, then post the pending entries."""
    s, cycle, bill, head = _paid_before_issue_with_an_unclassified_line(client, db, "p3")
    assert s.sync()["failed"] == 1
    head.credit_ledger_id = UUID(s.ledger("Other Charges Recovered"))     # what the line is credited to, as it stands
    db.commit()
    assert s.sync()["failed"] == 0
    s.sync()
    assert s.voucher_count(bill) == 1 and s.pending() == (0, [])
    assert s.bill(cycle).bill_status == BillStatus.PAID
    assert s.net_credit(s.ledger("Other Charges Recovered")) == D("700.00")
    s.assert_every_voucher_balances()


def test_a_different_ledger_cannot_be_chosen_for_a_bill_that_is_already_paid(client, db):
    """A paid bill's old line cannot be moved to another ledger from the app: the entry stays pending, unposted."""
    s, cycle, bill, head = _paid_before_issue_with_an_unclassified_line(client, db, "p4")
    head.credit_ledger_id = UUID(s.ledger("Sinking Fund"))
    db.commit()
    counts = s.sync()
    assert counts["failed"] == 1 and s.voucher_count(bill) == 0 and s.pending()[0] == 1
    assert s.net_credit(s.ledger("Sinking Fund")) == 0


def test_pending_count_and_list_agree_for_issued_bills_too(client, db):
    s, cycle, _ = _generated("p2", client, db)
    _issued_without_entry(s, cycle)
    n, docs = s.pending()
    assert n == len(docs) == 2 and {d["why"] for d in docs} == {"Issued, but not in the books"}
    assert s.sync()["failed"] == 0 and s.pending() == (0, [])


# ── helpers that must not disturb the caller's transaction ───────────────────
def test_a_failing_notice_or_audit_entry_does_not_undo_the_issue(client, db, monkeypatch):
    """The voucher, status and settlement of an issue stand when only the notice or audit entry could not be added."""
    from app.services.notification_service import NotificationService
    import app.services.audit_service as audit_module
    s, cycle, _ = _generated("n1", client, db)
    bill = s.bill(cycle)
    monkeypatch.setattr(NotificationService, "_dispatch", staticmethod(lambda n: (_ for _ in ()).throw(RuntimeError("down"))))
    monkeypatch.setattr(audit_module, "_jsonable", lambda v: (_ for _ in ()).throw(RuntimeError("cannot serialise")))
    assert s.issue(bill).status_code == 200
    after = s.bill(cycle)
    assert after.bill_status == BillStatus.ISSUED and after.issued_at is not None
    assert s.voucher_count(bill) == 1
    assert (s.notices(bill), s.issue_events(bill)) == (0, 0)            # only these two were lost, and nothing else
    monkeypatch.undo()
    assert s.issue(bill).status_code == 409                               # and a repeat still refuses


def test_the_commit_false_helpers_leave_earlier_work_in_the_session_and_return_none_on_failure(client, db, monkeypatch):
    from app.models.audit_log import AuditAction
    from app.services.audit_service import AuditService
    from app.services.notification_service import NotificationService
    import app.services.audit_service as audit_module
    s, cycle, _ = _generated("n2", client, db, flats=1)
    bill = s.bill(cycle)
    bill.remarks = "caller change"
    db.flush()
    monkeypatch.setattr(audit_module, "_jsonable", lambda v: (_ for _ in ()).throw(RuntimeError("cannot serialise")))
    assert AuditService.log(db=db, action=AuditAction.UPDATE, module="billing", entity_id=str(bill.id),
                            commit=False, new_values={"x": 1}) is None
    monkeypatch.undo()
    monkeypatch.setattr(NotificationService, "_dispatch", staticmethod(lambda n: (_ for _ in ()).throw(RuntimeError("down"))))
    assert NotificationService.send(db=db, user_id=s.resident_id, title="t", body="b", commit=False) is None
    monkeypatch.undo()
    assert bill.remarks == "caller change" and db.query(MaintenanceBill).filter_by(id=bill.id, remarks="caller change").count() == 1
    ok = NotificationService.send(db=db, user_id=s.resident_id, title="t", body="b", commit=False)
    assert ok is not None and db.query(Notification).filter_by(title="t").count() == 1       # still usable afterwards


# ── bulk preflight: a bill with an amount and no lines ───────────────────────
def test_a_bill_with_a_total_and_no_lines_is_refused_by_both_single_and_bulk_issue(client, db):
    s, cycle, _ = _generated("n3", client, db)
    empty = s.fresh(cycle)[1]
    assert empty.total_amount > 0
    db.query(InvoiceLineItem).filter_by(bill_id=empty.id).delete()
    db.commit()
    assert BillingService(db).issue_blockers(s.db.get(MaintenanceBill, empty.id)) == [
        f"Bill {empty.invoice_number} has an amount but no charge lines. Regenerate the cycle's bills."]
    r = s.issue_all(cycle)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail.startswith("Nothing was issued: 1 of 2 bills") and empty.invoice_number in detail and "no charge lines" in detail
    assert {b.bill_status for b in s.fresh(cycle)} == {BillStatus.GENERATED}
    assert db.query(Voucher).filter_by(society_id=s.society.id, source_type="maintenance_bill").count() == 0
    single = s.issue(empty)
    assert single.status_code == 422 and "no charge lines" in single.json()["detail"]
    assert s.fresh(cycle)[1].bill_status == BillStatus.GENERATED


def test_a_bill_with_no_lines_and_no_amount_is_not_blocked(client, db):
    s, cycle, _ = _generated("n4", client, db)
    zero = s.fresh(cycle)[1]
    db.query(InvoiceLineItem).filter_by(bill_id=zero.id).delete()
    zero.total_amount = zero.subtotal = zero.outstanding = D("0.00")
    db.commit()
    assert BillingService(db).issue_blockers(db.get(MaintenanceBill, zero.id)) == []
