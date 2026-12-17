"""Receipt numbers stay unique when payments are recorded at the same moment, on a real PostgreSQL.

A payment receipt and an online payment share one series ("RCP-<year>-<serial>") but live in two tables. The next number
was "highest so far + 1", read without any lock, so two overlapping payments of a society got the same number: one table
refuses the second (a 500 for the member), and across the two tables nothing refuses it at all. The series is now locked
for the transaction (bill_locks.lock_receipt_series), before the bills.

Each case holds one payment inside its transaction (its number taken, nothing committed), starts a second on the same
society, waits until PostgreSQL reports it blocked, then lets the first finish.
Skipped unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL database (see test_issue_concurrency_pg.py)."""
import threading
from datetime import date
from decimal import Decimal as D

import pytest

from app.modules.billing.models.billing import OnlinePaymentSubmission, PaymentMode, PaymentReceipt
from app.modules.billing.services import bill_locks
from app.modules.billing.services.billing_service import BillingService
from tests.billing.pg_support import PG, _wait_until_blocked, pg, setup  # noqa: F401  (fixtures)
from tests.billing.test_issue_concurrency_pg import _run, _user
from tests.billing.test_payment_locking_pg import _hold_in_payment, _issued_bill, _pay

pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


def _online(sess, email, flat_id, amount, bill_id=None):
    return BillingService(sess).create_online_payment_submission(
        flat_id=flat_id, amount=D(amount), payment_date=date.today(), payment_mode=PaymentMode.CASH,
        transaction_ref=None, bank_name=None, notes=None, user=_user(sess, email), bill_id=bill_id,
        require_screenshot=False).receipt_number


def _all_numbers(session, society_id):
    session.expire_all()
    return sorted([n for (n,) in session.query(PaymentReceipt.receipt_number).filter_by(society_id=society_id)]
                  + [n for (n,) in session.query(OnlinePaymentSubmission.receipt_number).filter_by(society_id=society_id)])


def test_pg_two_receipts_recorded_together_get_different_numbers(pg, setup, monkeypatch):
    client, session = setup
    s, cycle, _ = _issued_bill(client, session, "pgr1", flats=2)
    bills = s.fresh(cycle)
    society_id, ids = s.society.id, [b.id for b in bills]
    email = "mgr@fundpgr1.test"
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, ids[0], "100.00"), out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: _pay(sess, email, ids[1], "100.00"), out))
    a.start(); assert held.wait(30)
    b.start(); _wait_until_blocked(pg)                     # B is waiting for the receipt book, not failing
    assert "B" not in out
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok" and out["B"][0] == "ok", out
    assert out["A"][1] != out["B"][1]
    numbers = _all_numbers(session, society_id)
    assert len(numbers) == 2 and len(set(numbers)) == 2, numbers


def test_pg_a_receipt_and_an_online_payment_do_not_share_a_number(pg, setup, monkeypatch):
    """They are in two tables, so no constraint could have caught a repeat."""
    client, session = setup
    s, cycle, _ = _issued_bill(client, session, "pgr2", flats=2)
    bills = s.fresh(cycle)
    society_id, ids, flat2 = s.society.id, [b.id for b in bills], bills[1].flat_id
    email = "mgr@fundpgr2.test"
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, ids[0], "100.00"), out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: _online(sess, email, flat2, "50.00"), out))
    a.start(); assert held.wait(30)
    b.start(); _wait_until_blocked(pg)
    assert "B" not in out
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok" and out["B"][0] == "ok", out
    numbers = _all_numbers(session, society_id)
    assert len(numbers) == 2 and len(set(numbers)) == 2, numbers


def test_pg_an_online_payment_set_off_against_the_flats_bills_does_not_deadlock_with_a_payment_on_one_of_them(
        pg, setup, monkeypatch):
    """The receipt book is taken before the bills on both paths, so neither waits for what the other holds."""
    client, session = setup
    s, cycle, _ = _issued_bill(client, session, "pgr3", flats=1)
    bill = s.fresh(cycle)[0]
    bill_id, flat_id = bill.id, bill.flat_id
    email = "mgr@fundpgr3.test"
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, bill_id, "100.00"), out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: _online(sess, email, flat_id, "50.00"), out))
    a.start(); assert held.wait(30)
    b.start(); _wait_until_blocked(pg)
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok" and out["B"][0] == "ok", out        # a deadlock would have been aborted as an error
    assert out["A"][1] != out["B"][1]


def test_pg_a_wait_for_the_receipt_book_that_outlasts_the_timeout_is_a_retryable_409(pg, setup, monkeypatch):
    client, session = setup
    s, cycle, _ = _issued_bill(client, session, "pgr4", flats=2)
    bills = s.fresh(cycle)
    society_id, ids = s.society.id, [b.id for b in bills]
    email = "mgr@fundpgr4.test"
    monkeypatch.setattr(bill_locks, "LOCK_TIMEOUT_MS", 300)
    held, release = threading.Event(), threading.Event()
    _hold_in_payment(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: _pay(sess, email, ids[0], "100.00"), out))
    a.start(); assert held.wait(30)
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: _pay(sess, email, ids[1], "100.00"), out))
    b.start(); b.join(30)
    assert out["B"][:2] == ("http", 409) and "try again" in out["B"][2], out["B"]
    release.set()
    a.join(60)
    assert out["A"][0] == "ok", out
    assert len(_all_numbers(session, society_id)) == 1               # only A's receipt exists
    c = threading.Thread(name="C", target=_run, args=(pg, "C", lambda sess: _pay(sess, email, ids[1], "100.00"), out))
    c.start(); c.join(30)
    assert out["C"][0] == "ok", out["C"]
    assert len(set(_all_numbers(session, society_id))) == 2
