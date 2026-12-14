"""Phase 4: P1-09 (closed-year duplicate -> reversal proposal), P1-10 (maker-checker for human proposals), P1-11 (no one to
alert), P1-12 (notification error is not a failed scan), P2-01 (one dead-event alert per society), P2-02 (a partial scan
resolves what its working checks no longer detect)."""
import logging
from uuid import uuid4
from datetime import date, datetime, timedelta

import pytest
from fastapi import HTTPException

from app.models.notification import Notification
from app.modules.accounts.models.accounts import FinancialYearClosing, Voucher
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.legal import compliance
from app.modules.accounts_agent.models.agent import AgentAuditLog, AgentFinding, AgentProposal
from app.modules.accounts_agent.services import notify, proposals, queries
from tests.accounts_agent.helpers import Rig
from tests.accounts_agent.legal_helpers import LRig
from tests.accounts_agent.test_phase2_reliability import actions, duplicate_pair, findings
from tests.accounts_agent.test_phase3_rule_coverage import snapshot
from tests.conftest import make_society, make_user, place_in


@pytest.fixture
def rig(db):
    return Rig(db, "p4")


@pytest.fixture
def lrig(db):
    return LRig(db, "p4l")


def fourth_approver(rig):
    return place_in(rig.db, make_user(rig.db, f"approver{uuid4().hex[:8]}@agentp4.com", role="Committee Chairman"), rig.society)


# ── P1-10 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_p1_10_the_vouchers_maker_cannot_approve_a_correction_someone_else_proposed(rig, db):
    a, b = duplicate_pair(rig)
    worker.drain(db, "w")
    f = findings(db, rig.sid, "R-DUP-02")[0]
    p = proposals.create_proposal(db, rig.sid, f.id, rig.chair["user"])          # proposed by the chairman
    before = snapshot(db, rig.sid)
    for maker in (rig.manager["user"], rig.admin["user"]):                         # entered it / approved it
        with pytest.raises(HTTPException) as e:
            proposals.approve_proposal(db, rig.sid, p.id, maker, None)
        assert e.value.status_code == 403 and "made or approved" in e.value.detail
    assert db.get(AgentProposal, p.id).status == "PENDING" and snapshot(db, rig.sid) == before
    assert "proposal_self_approval_refused" in actions(db, rig.sid)


def test_p1_10_an_independent_approver_still_can(rig, db):
    a, b = duplicate_pair(rig)
    worker.drain(db, "w")
    f = findings(db, rig.sid, "R-DUP-02")[0]
    p = proposals.create_proposal(db, rig.sid, f.id, rig.chair["user"])
    proposals.approve_proposal(db, rig.sid, p.id, fourth_approver(rig)["user"], None)
    assert db.get(AgentProposal, p.id).status == "EXECUTED"


# ── P1-09 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def close_year_of(rig, v):
    start = v.voucher_date.replace(month=4, day=1) if v.voucher_date.month >= 4 else v.voucher_date.replace(year=v.voucher_date.year - 1, month=4, day=1)
    rig.db.add(FinancialYearClosing(society_id=rig.sid, fiscal_year=v.fiscal_year, year_start=start,
                                    year_end=start.replace(year=start.year + 1) - timedelta(days=1),
                                    closed_at=datetime.utcnow()))
    rig.db.commit()


def test_p1_09_a_duplicate_in_a_closed_year_gets_a_reversal_proposal_and_balances_net_to_zero(rig, db):
    a, b = duplicate_pair(rig)
    worker.drain(db, "w")
    close_year_of(rig, b)
    f = findings(db, rig.sid, "R-DUP-02")[0]
    v = db.get(Voucher, f.voucher_id)
    p = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    assert p.action_type == "reverse_voucher" and "closed" in p.title
    # maker-checker still applies
    with pytest.raises(HTTPException) as e:
        proposals.approve_proposal(db, rig.sid, p.id, rig.admin["user"], None)
    assert e.value.status_code == 403
    proposals.approve_proposal(db, rig.sid, p.id, fourth_approver(rig)["user"], None)
    db.refresh(v)
    rev = db.query(Voucher).filter(Voucher.reversal_of_id == v.id).one()
    assert db.get(AgentProposal, p.id).status == "EXECUTED" and v.reversed_at is not None and not v.is_cancelled
    assert rev.voucher_date > v.voucher_date or rev.fiscal_year != v.fiscal_year          # posted in the open year
    mirror = sorted((str(e.account_id), e.credit, e.debit) for e in v.entries)
    assert mirror == sorted((str(e.account_id), e.debit, e.credit) for e in rev.entries)   # exact mirror: net zero
    assert db.get(AgentFinding, f.id).status == "RESOLVED"


def test_p1_09_a_stale_reversal_proposal_is_refused(rig, db):
    a, b = duplicate_pair(rig)
    worker.drain(db, "w")
    close_year_of(rig, b)
    f = findings(db, rig.sid, "R-DUP-02")[0]
    p = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    v = db.get(Voucher, f.voucher_id)
    v.narration = "changed after the proposal"
    db.commit()
    with pytest.raises(HTTPException) as e:
        proposals.approve_proposal(db, rig.sid, p.id, fourth_approver(rig)["user"], None)
    assert e.value.status_code == 409 and not db.query(Voucher).filter(Voucher.reversal_of_id == v.id).count()


def test_p1_09_an_open_year_duplicate_is_still_cancelled(rig, db):
    duplicate_pair(rig)
    worker.drain(db, "w")
    f = findings(db, rig.sid, "R-DUP-02")[0]
    assert proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"]).action_type == "cancel_voucher"


# ── P1-11 / P1-12 / P2-01 ──────────────────────────────────────────────────────────────────────────────────────────

def test_p1_11_a_society_with_nobody_to_alert_is_recorded_and_flagged(db):
    soc = make_society(db, f"Nobody Society {uuid4().hex[:8]}")
    db.commit()
    assert notify.notify_job_failure(db, soc.id, "e1", 6) == 0
    notify.notify_job_failure(db, soc.id, "e2", 6)
    db.commit()
    rows = db.query(AgentAuditLog).filter(AgentAuditLog.society_id == soc.id, AgentAuditLog.action == "alert_undeliverable").all()
    assert len(rows) == 1                                                      # once a day per alert, not per attempt
    assert queries.status(db, soc.id)["no_alert_recipients"] is True


def test_p1_11_a_society_with_an_administrator_is_not_flagged(rig, db):
    assert queries.status(db, rig.sid)["no_alert_recipients"] is False
    notify.notify_job_failure(db, rig.sid, "e1", 6)
    assert "alert_undeliverable" not in actions(db, rig.sid)


def test_p2_01_dead_event_alerts_are_one_per_society_not_one_per_event(rig, db):
    for i in range(5):
        notify.notify_job_failure(db, rig.sid, f"event-{i}", 6)
    db.commit()
    n = db.query(Notification).filter(Notification.user_id == rig.admin["user"].id, Notification.module == "accounts_agent",
                                      Notification.title == "Accounts Agent: monitoring job is failing").count()
    assert n == 1


def test_p1_12_a_notification_error_after_a_good_scan_is_not_reported_as_a_failed_scan(lrig, db, monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("push provider down")
    monkeypatch.setattr(worker.notify, "notify_findings", boom)
    with caplog.at_level(logging.ERROR):
        assert worker.scan_due(db) >= 1
    msgs = [r.getMessage() for r in caplog.records]
    assert any("notifying failed" in m for m in msgs) and not any("compliance scan failed" in m for m in msgs)
    assert actions(db, lrig.sid).count("compliance_scan") == 1                  # the scan itself was kept


# ── P2-02 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def owners_of_last_scan(db, sid):
    row = (db.query(AgentAuditLog).filter(AgentAuditLog.society_id == sid, AgentAuditLog.action == "compliance_scan")
           .order_by(AgentAuditLog.created_at.desc()).first())
    return row.details["owners"]


def test_p2_02_working_checks_resolve_their_own_findings_while_a_failed_check_keeps_its_own(lrig, db, monkeypatch):
    lrig.scan()
    owners = owners_of_last_scan(db, lrig.sid)
    open_rules = {f.rule_code for f in lrig.findings()}
    by_check = {}
    for rule in open_rules:
        for chk in owners.get(rule, []):
            by_check.setdefault(chk, set()).add(rule)
    assert len(by_check) >= 2, by_check
    quiet, broken = sorted(by_check)[:2]
    real = list(compliance.CHECKS) + list(compliance._residential())

    def patched():
        out = []
        for fn in real:
            if fn.__name__ == quiet:
                out.append(_named(lambda s: [], quiet))                       # ran fine and now finds nothing
            elif fn.__name__ == broken:
                out.append(_named(_raise, broken))
            else:
                out.append(fn)
        return out
    monkeypatch.setattr(compliance, "CHECKS", patched())
    monkeypatch.setattr(compliance, "_residential", lambda: [])
    before_broken = {f.id for f in lrig.findings() if f.rule_code in by_check[broken]}
    out = lrig.scan()
    assert out["status"] == "partial" and out["failed_checks"] == [broken]
    assert out["auto_resolved"] >= 1
    resolved = {f.rule_code for f in lrig.findings(open_only=False) if f.status == "RESOLVED"}
    assert by_check[quiet] - by_check.get(broken, set()) <= resolved               # the working check's findings closed
    assert {f.id for f in lrig.findings() if f.rule_code in by_check[broken]} == before_broken   # the broken one's did not


def _raise(s):
    raise RuntimeError("check blew up")


def _named(fn, name):
    fn.__name__ = name
    return fn


def test_p2_02_with_no_earlier_scan_a_partial_scan_still_resolves_nothing(lrig, db, monkeypatch):
    real = list(compliance.CHECKS)
    monkeypatch.setattr(compliance, "CHECKS", [_named(_raise, real[0].__name__)] + real[1:])
    out = lrig.scan()
    assert out["status"] == "partial" and out["auto_resolved"] == 0
