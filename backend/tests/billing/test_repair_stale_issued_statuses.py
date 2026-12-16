"""The one-off repair of bills stored as "issued" that were paid: dry run by default, status only, rerunnable, all or nothing."""
import importlib.util
import os
from decimal import Decimal as D

import pytest

from app.models.audit_log import AuditLog
from app.modules.billing.models.billing import BillStatus, MaintenanceBill
from tests.billing.test_issue_safety import Rig, B


def _load(name):
    path = os.path.join(os.path.dirname(__file__), "..", "..", "scripts", name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fix = _load("repair_stale_issued_bill_statuses")


def _scenario(client, db, tag):
    """Five issued bills: 0 paid in full and 1 part paid, both stored as 'issued' (the damage), 2 truly unpaid,
    3 correctly 'paid' and 4 correctly 'partially_paid'."""
    s = Rig(client, db, tag, flats=5).maintenance()
    cycle = s.cycle("Repair")
    assert s.generate(cycle).status_code == 200 and s.issue_all(cycle).status_code == 200
    bills = {str(b.flat_id): b for b in s.fresh(cycle)}
    by_flat = [bills[str(f.id)] for f in s.flats]
    s.pay(by_flat[0], by_flat[0].total_amount)
    s.pay(by_flat[1], D("400.00"))
    s.pay(by_flat[3], by_flat[3].total_amount)
    s.pay(by_flat[4], D("250.00"))
    ids = [b.id for b in by_flat]
    for i in (0, 1):                                               # the damage: status written over by a repeated issue
        db.get(MaintenanceBill, ids[i]).bill_status = BillStatus.ISSUED
    db.commit()
    return s, ids


def _status(db, ids):
    db.expire_all()
    return [db.get(MaintenanceBill, i).bill_status.value for i in ids]


def _conn(db):
    return db.connection()


def test_dry_run_reports_aggregates_and_writes_nothing(client, db):
    s, ids = _scenario(client, db, "r1")
    before = fix.snapshot(_conn(db))
    report = fix.repair(_conn(db))
    assert (report["candidates"], report["to_paid"], report["to_partially_paid"], report["skipped"], report["updated"]) == (2, 1, 1, 0, 0)
    assert report["applied"] is False and D(report["outstanding_part_paid"]) == D(report["billed_part_paid"]) - D("400.00")
    assert _status(db, ids) == ["issued", "issued", "issued", "paid", "partially_paid"]
    assert fix.snapshot(_conn(db)) == before
    assert db.query(AuditLog).filter_by(user_email=fix.ACTOR).count() == 0


def test_apply_changes_only_the_two_statuses_and_records_before_and_after(client, db):
    s, ids = _scenario(client, db, "r2")
    before = fix.snapshot(_conn(db))
    report = fix.repair(_conn(db), apply=True, expect_paid=1, expect_part_paid=1)
    assert report["applied"] is True and report["updated"] == 2
    assert _status(db, ids) == ["paid", "partially_paid", "issued", "paid", "partially_paid"]
    after = fix.snapshot(_conn(db))
    for name in fix.INVARIANTS:                                    # amounts, payments, vouchers, ledger: all as they were
        assert after[name] == before[name], name
    assert after["status"]["issued"] == before["status"]["issued"] - 2
    rows = db.query(AuditLog).filter_by(user_email=fix.ACTOR).all()
    assert sorted((r.old_values["status"], r.new_values["status"]) for r in rows) == [("issued", "paid"), ("issued", "partially_paid")]
    assert {r.entity_id for r in rows} == {str(ids[0]), str(ids[1])}


def test_rerunning_after_the_repair_finds_nothing_and_changes_nothing(client, db):
    s, ids = _scenario(client, db, "r3")
    fix.repair(_conn(db), apply=True, expect_paid=1, expect_part_paid=1)
    again = fix.repair(_conn(db), apply=True, expect_paid=1, expect_part_paid=1)
    assert (again["candidates"], again["updated"]) == (0, 0)
    assert db.query(AuditLog).filter_by(user_email=fix.ACTOR).count() == 2
    assert _status(db, ids) == ["paid", "partially_paid", "issued", "paid", "partially_paid"]


def test_apply_refuses_without_the_counts_from_the_dry_run_or_when_they_differ(client, db):
    s, ids = _scenario(client, db, "r4")
    for kwargs in ({}, {"expect_paid": 1}, {"expect_paid": 2, "expect_part_paid": 1}, {"expect_paid": 1, "expect_part_paid": 0}):
        with pytest.raises(fix.RepairAbort):
            fix.repair(_conn(db), apply=True, **kwargs)
    assert _status(db, ids) == ["issued", "issued", "issued", "paid", "partially_paid"]
    assert db.query(AuditLog).filter_by(user_email=fix.ACTOR).count() == 0


def test_a_bill_whose_records_do_not_explain_its_payment_is_skipped_and_stops_the_apply(client, db):
    s, ids = _scenario(client, db, "r5")
    tampered = db.get(MaintenanceBill, ids[1])
    tampered.paid_amount = D("500.00")                              # no receipt backs this figure
    tampered.outstanding = tampered.total_amount - D("500.00")
    db.commit()
    report = fix.repair(_conn(db))
    assert (report["to_paid"], report["to_partially_paid"], report["skipped"]) == (1, 0, 1)
    assert "not explained" in next(iter(report["skipped_reasons"]))
    with pytest.raises(fix.RepairAbort):
        fix.repair(_conn(db), apply=True, expect_paid=1, expect_part_paid=0)
    assert _status(db, ids)[:2] == ["issued", "issued"]           # all or nothing: the good one was not repaired alone


def test_a_bill_without_exactly_one_live_voucher_or_with_a_reversed_receipt_is_not_repaired(client, db):
    from app.modules.accounts.models.accounts import Voucher
    s, ids = _scenario(client, db, "r6")
    v = db.query(Voucher).filter_by(source_type="maintenance_bill", source_id=ids[0], is_cancelled=False).one()
    v.is_cancelled = True
    db.commit()
    report = fix.repair(_conn(db))
    assert (report["to_paid"], report["to_partially_paid"], report["skipped"]) == (0, 1, 1)
    assert "exactly one live voucher" in next(iter(report["skipped_reasons"]))
    assert _status(db, ids)[0] == "issued"


def test_cancelled_inactive_and_unpaid_bills_are_never_candidates(client, db):
    s, ids = _scenario(client, db, "r7")
    db.get(MaintenanceBill, ids[0]).is_active = False
    db.get(MaintenanceBill, ids[1]).bill_status = BillStatus.CANCELLED
    db.commit()
    assert fix.repair(_conn(db))["candidates"] == 0


def test_a_candidate_that_changes_between_the_plan_and_the_update_stops_the_apply(client, db, monkeypatch):
    """The plan is made again from the locked rows; if a bill's verdict is no longer what was planned, nothing is done."""
    s, ids = _scenario(client, db, "r8")
    real, calls = fix.candidates, []

    def drifting(conn, society_code=None, lock=False):
        rows = real(conn, society_code, lock)
        calls.append(lock)
        if lock:                                                    # the locked re-read sees a bill that has since changed
            rows[0]["paid_amount"] = D(rows[0]["paid_amount"]) + D("1.00")
        return rows

    monkeypatch.setattr(fix, "candidates", drifting)
    with pytest.raises(fix.RepairAbort, match="changed after the plan"):
        fix.repair(_conn(db), apply=True, expect_paid=1, expect_part_paid=1)
    assert calls[:2] == [False, True]
    assert _status(db, ids) == ["issued", "issued", "issued", "paid", "partially_paid"]
    assert db.query(AuditLog).filter_by(user_email=fix.ACTOR).count() == 0


def test_a_part_paid_bill_is_repaired_without_inventing_a_paid_at(client, db):
    """paid_at is written by the application only when a bill is paid in full: part-paid bills correctly have none."""
    s, ids = _scenario(client, db, "r9")
    assert db.get(MaintenanceBill, ids[1]).paid_at is None
    fix.repair(_conn(db), apply=True, expect_paid=1, expect_part_paid=1)
    db.expire_all()
    assert db.get(MaintenanceBill, ids[1]).bill_status == BillStatus.PARTIALLY_PAID and db.get(MaintenanceBill, ids[1]).paid_at is None
    assert db.get(MaintenanceBill, ids[0]).paid_at is not None                # the full payment's own timestamp, untouched
