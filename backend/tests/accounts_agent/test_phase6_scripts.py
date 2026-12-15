"""Phase 6: the two one-off admin tools (P5-01 payroll source-id backfill, P2-03 re-check of old vouchers).
Both are dry-run by default and change nothing but the one thing they say they change."""
import importlib.util
import os
import uuid
from datetime import date

import pytest

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent.models.agent import AgentEvent
from tests.accounts_agent.helpers import Rig
from tests.accounts_agent.test_phase5_posting import paid_run


def _load(name):
    path = os.path.join(os.path.dirname(__file__), "..", "..", "scripts", name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


backfill = _load("backfill_payroll_payment_source_ids")
recheck = _load("recheck_old_vouchers")


def _make_legacy(db, run, v):
    from app.modules.payroll.models.payroll import Payslip
    slips = db.query(Payslip).filter(Payslip.run_id == uuid.UUID(run["id"])).all()
    v.source_id = backfill.legacy_id(slips)
    db.flush()
    return slips


# ── P5-01 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_backfill_dry_run_reports_and_changes_nothing(client, db):
    society, run, v = paid_run(client, db, "p6a")
    slips = _make_legacy(db, run, v)
    old = v.source_id
    rows = backfill.plan(db, society.id)
    assert [r["outcome"] for r in rows] == ["will-change"]
    assert rows[0]["new_source_id"] == str(min((p.id for p in slips), key=str))
    db.refresh(v)
    assert v.source_id == old                                              # plan() writes nothing


def test_backfill_apply_rewrites_only_source_id_and_is_idempotent(client, db):
    society, run, v = paid_run(client, db, "p6b")
    slips = _make_legacy(db, run, v)
    snap = (v.voucher_number, v.amount, v.voucher_date, v.narration, v.is_cancelled, v.approval_status)
    rows = backfill.plan(db, society.id)
    assert backfill.apply(db, society.id, rows) == 1
    db.refresh(v)
    assert v.source_id == min((p.id for p in slips), key=str)
    assert snap == (v.voucher_number, v.amount, v.voucher_date, v.narration, v.is_cancelled, v.approval_status)
    again = backfill.plan(db, society.id)
    assert [r["outcome"] for r in again] == ["already-done"]
    assert backfill.apply(db, society.id, again) == 0


def test_backfill_skips_what_it_cannot_prove(client, db):
    society, run, v = paid_run(client, db, "p6c")
    v.source_id = uuid.uuid4()                                              # a hash no batch reproduces
    db.flush()
    rows = backfill.plan(db, society.id)
    assert rows[0]["outcome"] == "skipped" and rows[0]["new_source_id"] == ""
    assert backfill.apply(db, society.id, rows) == 0


def test_backfill_skips_when_the_amount_does_not_agree(client, db):
    society, run, v = paid_run(client, db, "p6d")
    _make_legacy(db, run, v)
    v.amount = v.amount + 1
    db.flush()
    rows = backfill.plan(db, society.id)
    assert rows[0]["outcome"] == "skipped" and "differs" in rows[0]["reason"]


# ── P2-03 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def rig(db):
    return Rig(db, "p6")


def _window(rig):
    return date(2000, 1, 1), date(2100, 1, 1)


def test_recheck_dry_run_queues_nothing(rig, db):
    rig.payment(3, "bank", 500)
    a, b = _window(rig)
    before = db.query(AgentEvent).filter(AgentEvent.society_id == rig.sid).count()
    r = recheck.queue_rechecks(db, rig.sid, a, b)
    assert r["to_queue"] >= 1 and r["queued"] == 0
    assert db.query(AgentEvent).filter(AgentEvent.society_id == rig.sid).count() == before


def test_recheck_apply_queues_once_per_voucher_and_changes_no_voucher(rig, db):
    v = rig.payment(3, "bank", 500)
    a, b = _window(rig)
    snap = (v.amount, v.is_cancelled, v.approval_status)
    first = recheck.queue_rechecks(db, rig.sid, a, b, apply=True)
    assert first["queued"] == first["to_queue"] >= 1
    ev = db.query(AgentEvent).filter(AgentEvent.society_id == rig.sid, AgentEvent.idempotency_key.like("%recheck%")).all()
    assert len(ev) == first["queued"] and all(e.status == "pending" and e.event_type == "voucher.created" for e in ev)
    again = recheck.queue_rechecks(db, rig.sid, a, b, apply=True)
    assert again["queued"] == 0 and again["already_queued"] == first["in_window"]
    db.refresh(v)
    assert snap == (v.amount, v.is_cancelled, v.approval_status)


def test_recheck_respects_the_window_the_limit_and_cancelled_vouchers(rig, db):
    v = rig.payment(3, "bank", 500)
    rig.payment(4, "bank", 600)
    assert recheck.queue_rechecks(db, rig.sid, date(1990, 1, 1), date(1990, 12, 31))["in_window"] == 0
    r = recheck.queue_rechecks(db, rig.sid, *_window(rig), limit=1, apply=True)
    assert r["queued"] == 1
    v.is_cancelled = True
    db.flush()
    assert recheck.queue_rechecks(db, rig.sid, *_window(rig), token="t2")["in_window"] == r["in_window"] - 1
