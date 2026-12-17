"""A payment, a cancellation and an advance set-off lock the bill before they read it, on a real PostgreSQL.

Issuing already locked its bill (test_issue_concurrency_pg.py). The other writers of paid_amount / outstanding /
bill_status did not, so a payment that read the bill before an issue committed could validate and write stale figures
over it. Each case below holds one session inside its change, with the bill row locked and nothing committed, starts a
second session on the same bill, waits until PostgreSQL reports it blocked, and then lets the first finish. Without the
lock the second session would have read the old status and gone through.

Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL database (see test_issue_concurrency_pg.py)."""
import threading
from datetime import date
from decimal import Decimal as D

import pytest

from app.modules.billing.models.billing import BillStatus, MaintenanceBill, PaymentAllocation, PaymentMode
from app.modules.billing.services import bill_locks
from app.modules.billing.services.allocations import PaymentAllocator
from app.modules.billing.services.billing_service import BillingService
from tests.billing.pg_support import PG, _wait_until_blocked, pg, setup  # noqa: F401  (fixtures)
from tests.billing.test_issue_concurrency_pg import _advance_then_generate, _hold_the_lock, _run, _user
from tests.billing.test_issue_safety import Rig

pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


def _pay(sess, email, bill_id, amount):
    return BillingService(sess).record_payment(
        {"bill_id": bill_id, "amount": D(amount), "payment_date": date.today(), "payment_mode": PaymentMode.CASH},
        _user(sess, email)).receipt_number


def _hold_in_payment(monkeypatch, thread_name, started: threading.Event, release: threading.Event):
    """Stop `thread_name` inside its payment, after the bill is locked and checked and before anything is committed."""
    real = BillingService._apply_payment_to_bill

    def hold(self, bill, amount, payment_date, user):
        real(self, bill, amount, payment_date, user)
        if threading.current_thread().name == thread_name and not started.is_set():
            started.set()
            assert release.wait(60), "the test never released the held lock"

    monkeypatch.setattr(BillingService, "_apply_payment_to_bill", hold)


def _issued_bill(client, session, tag, flats=1):
    s = Rig(client, session, tag, flats).maintenance()
    cycle = s.cycle("Locking")
    assert s.generate(cycle).status_code == 200
    assert s.issue_all(cycle).status_code == 200
    return s, cycle, s.fresh(cycle)[0]


def _final(session, bill_id):
    session.expire_all()
    return session.get(MaintenanceBill, bill_id)


def test_pg_a_payment_waits_for_an_issue_in_progress_and_is_checked_against_the_status_it_leaves(pg, setup, monkeypatch):
    """The issue settles the bill from the flat's advance; the payment that was waiting must see it paid."""
    client, session = setup
    s, cycle = _advance_then_generate(client, session, "pgl1", flats=1)
    bill_id = s.fresh(cycle)[0].id
    email = "mgr@fundpgl1.test"
    held, release = threading.Event(), threading.Event()
    _hold_the_lock(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: BillingService(sess).issue_bill(
        bill_id, _user(sess, email)).bill_status, out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: _pay(sess, email, bill_id, "100.00"), out))
    a.start(); assert held.wait(30)
    b.start(); _wait_until_blocked(pg)
    assert "B" not in out
    release.set()
    a.join(60); b.join(60)
    assert out["A"] == ("ok", BillStatus.PAID), out
    assert out["B"][:2] == ("http", 409) and "already fully paid" in out["B"][2], out["B"]
    final = _final(session, bill_id)
    assert final.bill_status == BillStatus.PAID and final.paid_amount == final.total_amount and final.outstanding == 0


def test_pg_two_payments_cannot_together_pay_more_than_is_outstanding(pg, setup, monkeypatch):
    client, session = setup
    s, cycle, bill = _issued_bill(client, session, "pgl2")
    bill_id, total = bill.id, D(bill.total_amount)
    part = (total * D("0.6")).quantize(D("0.01"))                      # 60% twice is more than the bill
    email = "mgr@fundpgl2.test"
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, bill_id, part), out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: _pay(sess, email, bill_id, part), out))
    a.start(); assert held.wait(30)
    b.start(); _wait_until_blocked(pg)
    assert "B" not in out
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok", out
    assert out["B"][:2] == ("http", 422) and "exceeds outstanding" in out["B"][2], out["B"]
    final = _final(session, bill_id)
    assert final.paid_amount == part and final.outstanding == total - part and final.bill_status == BillStatus.PARTIALLY_PAID


def test_pg_two_part_payments_are_both_counted(pg, setup, monkeypatch):
    """Without the lock the second one added its amount to the figure it had read before the first committed."""
    client, session = setup
    s, cycle, bill = _issued_bill(client, session, "pgl3")
    bill_id, total = bill.id, D(bill.total_amount)
    part = (total * D("0.25")).quantize(D("0.01"))
    email = "mgr@fundpgl3.test"
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, bill_id, part), out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: _pay(sess, email, bill_id, part), out))
    a.start(); assert held.wait(30)
    b.start(); _wait_until_blocked(pg)
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok" and out["B"][0] == "ok", out
    final = _final(session, bill_id)
    assert final.paid_amount == 2 * part and final.outstanding == total - 2 * part
    assert final.bill_status == BillStatus.PARTIALLY_PAID


def test_pg_a_bill_cannot_be_cancelled_while_a_payment_is_settling_it(pg, setup, monkeypatch):
    client, session = setup
    s, cycle, bill = _issued_bill(client, session, "pgl4")
    bill_id, total = bill.id, D(bill.total_amount)
    email = "mgr@fundpgl4.test"
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, bill_id, total), out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: BillingService(sess).cancel_bill(
        bill_id, "duplicate", _user(sess, email)).bill_status, out))
    a.start(); assert held.wait(30)
    b.start(); _wait_until_blocked(pg)
    assert "B" not in out
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok", out
    assert out["B"][:2] == ("http", 409) and "paid bill" in out["B"][2], out["B"]
    final = _final(session, bill_id)
    assert final.bill_status == BillStatus.PAID and final.cancelled_at is None


def test_pg_an_on_bill_online_payment_waits_and_is_checked_against_the_committed_bill(pg, setup, monkeypatch):
    client, session = setup
    s, cycle, bill = _issued_bill(client, session, "pgl5")
    bill_id, flat_id, total = bill.id, bill.flat_id, D(bill.total_amount)
    email = "mgr@fundpgl5.test"
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)

    def online(sess):
        return BillingService(sess).create_online_payment_submission(
            flat_id=flat_id, amount=D("100.00"), payment_date=date.today(), payment_mode=PaymentMode.CASH,
            transaction_ref=None, bank_name=None, notes=None, user=_user(sess, email), bill_id=bill_id,
            require_screenshot=False).receipt_number

    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, bill_id, total), out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", online, out))
    a.start(); assert held.wait(30)
    b.start(); _wait_until_blocked(pg)
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok", out
    assert out["B"][:2] == ("http", 409) and "already fully paid" in out["B"][2], out["B"]
    session.expire_all()
    assert session.query(PaymentAllocation).filter_by(bill_id=bill_id).count() == 0     # nothing was set off
    assert _final(session, bill_id).paid_amount == total


def test_pg_setting_a_flats_advance_off_waits_for_a_payment_on_its_bill(pg, setup, monkeypatch):
    """apply_credit locks the flat's open bills; after waiting it sees the bill the payment has already settled."""
    client, session = setup
    s, cycle, bill = _issued_bill(client, session, "pgl6")
    bill_id, flat_id, total = bill.id, bill.flat_id, D(bill.total_amount)
    email = "mgr@fundpgl6.test"
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, bill_id, total), out))

    def set_off(sess):
        made = PaymentAllocator(sess).apply_credit(flat_id, _user(sess, email))
        sess.commit()
        return len(made)

    b = threading.Thread(name="B", target=_run, args=(pg, "B", set_off, out))
    a.start(); assert held.wait(30)
    b.start(); _wait_until_blocked(pg)
    assert "B" not in out
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok" and out["B"] == ("ok", 0), out         # the bill was paid in full: nothing left to set off
    assert _final(session, bill_id).paid_amount == total


def test_pg_a_wait_that_outlasts_the_timeout_is_a_retryable_409_and_changes_nothing(pg, setup, monkeypatch):
    client, session = setup
    s, cycle, bill = _issued_bill(client, session, "pgl7")
    bill_id, total = bill.id, D(bill.total_amount)
    email = "mgr@fundpgl7.test"
    monkeypatch.setattr(bill_locks, "LOCK_TIMEOUT_MS", 300)
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, bill_id, "100.00"), out))
    a.start(); assert held.wait(30)
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: _pay(sess, email, bill_id, "100.00"), out))
    b.start(); b.join(30)                                              # gives up by itself, A still holds the lock
    assert out["B"][:2] == ("http", 409) and "try again" in out["B"][2], out["B"]
    release.set()
    a.join(60)
    assert out["A"][0] == "ok", out
    final = _final(session, bill_id)
    assert final.paid_amount == D("100.00") and final.outstanding == total - D("100.00")
    # and the wait is not left switched on for the rest of the transaction: a new request is not refused
    c = threading.Thread(name="C", target=_run, args=(pg, "C", lambda sess: _pay(sess, email, bill_id, "50.00"), out))
    c.start(); c.join(30)
    assert out["C"][0] == "ok", out["C"]


def test_pg_bills_locked_together_are_locked_in_the_same_order_whatever_order_they_are_asked_for(pg, setup):
    """Two sessions asking for the same two bills in opposite orders do not deadlock: the second waits for the first."""
    from sqlalchemy.orm import Session
    client, session = setup
    s, cycle, bill = _issued_bill(client, session, "pgl8", flats=2)
    ids = [b.id for b in s.fresh(cycle)]
    assert len(ids) == 2
    first_has_them, release, out = threading.Event(), threading.Event(), {}

    def first():
        with Session(pg) as sess:
            bill_locks.lock_bills(sess, ids)
            first_has_them.set()
            release.wait(60)
            sess.rollback()
            out["A"] = "ok"

    def second():
        with Session(pg) as sess:
            bill_locks.lock_bills(sess, list(reversed(ids)))
            sess.rollback()
            out["B"] = "ok"

    a = threading.Thread(target=first); b = threading.Thread(target=second)
    a.start(); assert first_has_them.wait(30)
    b.start(); _wait_until_blocked(pg)
    assert "B" not in out
    release.set()
    a.join(60); b.join(60)
    assert out == {"A": "ok", "B": "ok"}
