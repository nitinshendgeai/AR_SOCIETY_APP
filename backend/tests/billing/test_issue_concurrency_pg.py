"""Two overlapping issue requests on a real PostgreSQL: row locks, committed-status rereads and one transition only.

A sequential unit test cannot show this: SQLite ignores FOR UPDATE and the test session is one connection. Skipped
unless AGENT_TEST_PG_URL points at a THROWAWAY PostgreSQL database, e.g.
    AGENT_TEST_PG_URL=postgresql://postgres@127.0.0.1:54329/issue_test pytest tests/billing/test_issue_concurrency_pg.py
The schema is created (and dropped) by the test run."""
import threading
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.models.notification import Notification
from app.models.user import User
from app.modules.accounts.models.accounts import Voucher
from app.modules.billing.models.billing import BillStatus, MaintenanceBill
from app.modules.billing.services.allocations import PaymentAllocator
from app.modules.billing.services.billing_service import BillingService
from tests.billing.pg_support import PG, _wait_until_blocked, pg, setup  # noqa: F401  (fixtures)
from tests.billing.test_issue_safety import Rig

pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


def _hold_the_lock(monkeypatch, thread_name, started: threading.Event, release: threading.Event):
    """Make `thread_name` stop inside its first issue (the bill's row lock held, the bill marked issued but not committed)
    until `release` is set. No timing: the test sets `release` only once it has SEEN the other session waiting."""
    real, once = PaymentAllocator.apply_credit, threading.Event()

    def hold(self, flat_id, user):
        if threading.current_thread().name == thread_name and not once.is_set():
            once.set()
            started.set()
            assert release.wait(60), "the test never released the held lock"
        return real(self, flat_id, user)

    monkeypatch.setattr(PaymentAllocator, "apply_credit", hold)


def _run(pg, name, fn, out):
    with Session(pg) as sess:
        try:
            out[name] = ("ok", fn(sess))
        except HTTPException as exc:
            out[name] = ("http", exc.status_code, str(exc.detail))
        except Exception as exc:  # noqa: BLE001
            out[name] = ("error", repr(exc))


def _user(sess, email):
    return sess.query(User).filter_by(email=email).one()


def _advance_then_generate(client, session, tag, flats):
    """A society whose first flat paid an advance before the bill, so issuing that bill settles it at once."""
    s = Rig(client, session, tag, flats).maintenance()
    r = client.post("/api/v1/billing/online-payments", headers=s.h, data={
        "flat_id": str(s.flats[0].id), "amount": "5000.00", "payment_date": str(date.today()), "payment_mode": "cash"})
    assert r.status_code == 201, r.text
    cycle = s.cycle("Overlap")
    assert s.generate(cycle).status_code == 200
    return s, cycle


def _bill_facts(session, bill):
    session.expire_all()
    vouchers = session.query(Voucher).filter_by(source_type="maintenance_bill", source_id=bill.id, is_cancelled=False).count()
    notices = session.query(Notification).filter_by(entity_id=str(bill.id)).count()
    events = session.query(AuditLog).filter(AuditLog.entity_id == str(bill.id),
                                            AuditLog.new_values["status"].as_string() == "issued").count()
    return vouchers, notices, events


def test_pg_a_second_issue_all_waits_for_the_first_then_skips_the_bill_it_already_settled(pg, setup, monkeypatch):
    client, session = setup
    s, cycle = _advance_then_generate(client, session, "pgc1", flats=1)
    bill = s.fresh(cycle)[0]
    bill_id, cycle_id = bill.id, bill.cycle_id
    email = "mgr@fundpgc1.test"
    held, release = threading.Event(), threading.Event()
    _hold_the_lock(monkeypatch, "A", held, release)
    out = {}
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: BillingService(sess).issue_all_bills(
        cycle_id, _user(sess, email)), out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: BillingService(sess).issue_all_bills(
        cycle_id, _user(sess, email)), out))
    a.start()
    assert held.wait(30)                                  # A has the bill locked, issued but not yet committed
    b.start()
    _wait_until_blocked(pg)                               # B is really waiting on A's row lock
    assert "B" not in out
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok" and out["B"][0] == "ok", out
    a_res, b_res = out["A"][1], out["B"][1]
    assert (a_res["issued"], a_res["already_issued"], a_res["already_paid"], a_res["skipped"], a_res["failed"],
            a_res["not_attempted"], a_res["complete"]) == (1, 0, 0, 0, 0, 0, True), a_res
    assert (b_res["issued"], b_res["already_issued"], b_res["already_paid"], b_res["skipped"], b_res["failed"],
            b_res["not_attempted"], b_res["complete"]) == (0, 0, 1, 0, 0, 0, True), b_res
    assert a_res["issued"] + b_res["issued"] == 1                  # exactly one issuance transition
    session.expire_all()
    final = session.get(MaintenanceBill, bill_id)
    assert final.bill_status == BillStatus.PAID and final.paid_amount == final.total_amount and final.outstanding == 0
    assert final.issued_at is not None
    assert _bill_facts(session, final) == (1, 1, 1)    # one voucher, one notice, one audit entry


def test_pg_two_single_issues_of_the_same_bill_only_one_succeeds(pg, setup, monkeypatch):
    client, session = setup
    s, cycle = _advance_then_generate(client, session, "pgc2", flats=1)
    bill = s.fresh(cycle)[0]
    bill_id = bill.id
    held, release = threading.Event(), threading.Event()
    _hold_the_lock(monkeypatch, "A", held, release)
    out = {}
    email = "mgr@fundpgc2.test"
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: BillingService(sess).issue_bill(
        bill_id, _user(sess, email)).bill_status, out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: BillingService(sess).issue_bill(
        bill_id, _user(sess, email)).bill_status, out))
    a.start(); assert held.wait(30); b.start()
    _wait_until_blocked(pg)
    assert "B" not in out
    release.set()
    a.join(60); b.join(60)
    assert out["A"] == ("ok", BillStatus.PAID)
    assert out["B"][:2] == ("http", 409) and "already paid" in out["B"][2], out["B"]
    session.expire_all()
    final = session.get(MaintenanceBill, bill_id)
    assert final.bill_status == BillStatus.PAID                     # B did not turn it back into "issued"
    assert _bill_facts(session, final) == (1, 1, 1)


def test_pg_two_overlapping_issue_all_runs_issue_every_bill_exactly_once(pg, setup, monkeypatch):
    client, session = setup
    s, cycle = _advance_then_generate(client, session, "pgc3", flats=4)
    bills = s.fresh(cycle)
    cycle_id, ids = bills[0].cycle_id, [b.id for b in bills]
    held, release = threading.Event(), threading.Event()
    _hold_the_lock(monkeypatch, "A", held, release)                  # A stops on its first bill; B starts behind it
    out, email = {}, "mgr@fundpgc3.test"
    a = threading.Thread(name="A", target=_run, args=(pg, "A", lambda sess: BillingService(sess).issue_all_bills(
        cycle_id, _user(sess, email)), out))
    b = threading.Thread(name="B", target=_run, args=(pg, "B", lambda sess: BillingService(sess).issue_all_bills(
        cycle_id, _user(sess, email)), out))
    a.start(); assert held.wait(30); b.start()
    _wait_until_blocked(pg)                                          # B reached A's first bill and waits for it
    release.set()
    a.join(60); b.join(60)
    assert out["A"][0] == "ok" and out["B"][0] == "ok", out
    a_res, b_res = out["A"][1], out["B"][1]
    assert a_res["issued"] + b_res["issued"] == 4                    # exactly four issuance transitions, one per bill
    assert a_res["failed"] == b_res["failed"] == 0 and a_res["skipped"] == b_res["skipped"] == 0
    assert a_res["not_attempted"] == b_res["not_attempted"] == 0 and a_res["complete"] and b_res["complete"]
    # every bill is either issued by this run or reported already issued/paid by the other: nothing is counted twice
    assert (a_res["issued"] + a_res["already_issued"] + a_res["already_paid"] == 4
            and b_res["issued"] + b_res["already_issued"] + b_res["already_paid"] == 4)
    session.expire_all()
    final = [session.get(MaintenanceBill, i) for i in ids]
    assert sorted(b.bill_status.value for b in final) == ["issued", "issued", "issued", "paid"]
    paid_bill, = [b for b in final if b.bill_status == BillStatus.PAID]
    assert paid_bill.paid_amount == paid_bill.total_amount and paid_bill.outstanding == 0     # settled from the advance
    assert all(b.paid_amount == 0 and b.outstanding == b.total_amount for b in final if b.bill_status == BillStatus.ISSUED)
    assert [_bill_facts(session, b)[0] for b in final] == [1, 1, 1, 1]                        # live vouchers per bill
    assert sum(_bill_facts(session, b)[1] for b in final) == 1                                # one notice (one resident)
    assert [_bill_facts(session, b)[2] for b in final] == [1, 1, 1, 1]                        # audit entries per bill
    assert session.query(Voucher).filter_by(society_id=s.society.id, source_type="maintenance_bill",
                                            is_cancelled=False).count() == 4


def test_pg_a_failing_audit_entry_or_notice_does_not_release_or_roll_back_the_callers_transaction(pg, setup, monkeypatch):
    """`commit=False` adds in a savepoint. When that fails, only it is undone: the caller's earlier change survives and
    its row lock is still held (nobody else can take the row), and the caller can still commit."""
    from app.models.audit_log import AuditAction
    from app.services.audit_service import AuditService
    from app.services.notification_service import NotificationService
    client, session = setup
    s, cycle = _advance_then_generate(client, session, "pgc8", flats=1)
    bill_id = s.fresh(cycle)[0].id
    user = _user(session, "mgr@fundpgc8.test")
    session.execute(text("select 1 from maintenance_bills where id = :i for update"), {"i": bill_id})
    session.execute(text("update maintenance_bills set remarks = 'caller change' where id = :i"), {"i": bill_id})

    import app.services.audit_service as audit_module
    monkeypatch.setattr(audit_module, "_jsonable", lambda v: (_ for _ in ()).throw(RuntimeError("cannot serialise")))
    assert AuditService.log(db=session, action=AuditAction.UPDATE, module="billing", entity_id=str(bill_id),
                            user=user, commit=False, new_values={"x": 1}) is None
    monkeypatch.undo()
    monkeypatch.setattr(NotificationService, "_dispatch", staticmethod(lambda n: (_ for _ in ()).throw(RuntimeError("down"))))
    assert NotificationService.send(db=session, user_id=user.id, title="t", body="b", commit=False) is None
    monkeypatch.undo()

    with Session(pg) as other:                                 # the caller still holds the row lock
        with pytest.raises(DBAPIError):
            other.execute(text("select 1 from maintenance_bills where id = :i for update nowait"), {"i": bill_id})
        other.rollback()
    assert session.execute(text("select remarks from maintenance_bills where id = :i"), {"i": bill_id}).scalar() == "caller change"
    session.commit()                                           # and can still commit what it did
    with Session(pg) as other:
        assert other.execute(text("select remarks from maintenance_bills where id = :i"), {"i": bill_id}).scalar() == "caller change"


def test_pg_a_payment_date_correction_into_a_closed_ledger_is_refused_and_works_once_reopened(pg, setup):
    """The receipt date correction on a real PostgreSQL: refused with the live entry, date and allocations untouched,
    then done once, with one live entry, when the ledger is reopened."""
    from tests.billing.test_payment_date_closed_ledger import NEW, _change, _facts, _paid_into_a_custom_cash_ledger
    client, session = setup
    s, cycle, ledger, sub = _paid_into_a_custom_cash_ledger(client, session, "pgc6")
    before = _facts(s, sub, cycle)
    assert len(before["vouchers"]) == 1
    s.close(str(ledger.id))
    r = _change(s, sub)
    assert r.status_code == 409 and "Reopen" in r.json()["detail"]
    assert _facts(s, sub, cycle) == before
    s.close(str(ledger.id), closed=False)
    assert _change(s, sub).status_code == 200
    after = _facts(s, sub, cycle)
    assert after["date"] == NEW and len(after["vouchers"]) == 1 and after["cancelled"] == 1
    assert after["vouchers"][0][0] != before["vouchers"][0][0]
    assert (after["allocated"], after["paid"], after["outstanding"], after["pending"]) == (
        before["allocated"], before["paid"], before["outstanding"], 0)
