"""Uniform Accounts Agent remarks: deterministic, evidence-backed, append-only, society-isolated, idempotent."""
import uuid

import pytest
from fastapi import HTTPException

from app.modules.accounts.services.accounts_service import AccountsService
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import AgentFinding, AgentProposal, AgentRemark
from app.modules.accounts_agent.services import proposals, remarks
from tests.accounts_agent.helpers import Rig
from tests.conftest import make_user

API = "/api/v1/accounts-agent"


@pytest.fixture
def rig(db):
    return Rig(db, "rmk")


def _dup(rig, db):
    ven = rig.vendor()
    rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    second = rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    worker.run_once(db, "w", limit=500)
    f = db.query(AgentFinding).filter(AgentFinding.voucher_id == second.id, AgentFinding.rule_code == "R-DUP-02").one()
    return second, f


def _rows(db, sid, **kw):
    q = db.query(AgentRemark).filter(AgentRemark.society_id == sid)
    for k, v in kw.items():
        q = q.filter(getattr(AgentRemark, k) == v)
    return q.order_by(AgentRemark.created_at, AgentRemark.id).all()


def _types(db, sid, **kw):
    return [r.event_type for r in _rows(db, sid, **kw)]


# 1. finding remarks ------------------------------------------------------------------------------------------------

def test_a_finding_gets_one_evidence_backed_remark_from_the_agent(rig, db):
    v, f = _dup(rig, db)
    (r,) = _rows(db, rig.sid, finding_id=f.id)
    assert r.event_type == "finding_detected" and r.source == "agent" and r.actor_id is None
    assert r.generated_by == "deterministic" and r.society_id == rig.sid and r.proposal_id is None
    assert v.voucher_number in r.text and f.title in r.text and f.rule_code in r.text
    assert "confirmed rule failure" in r.text and "Recommended action" in r.text
    d = r.details
    assert d["rule_code"] == "R-DUP-02" and d["transaction_ref"] == v.voucher_number and d["recommended_action"] == f.recommended_action
    assert d["evidence"] and not any(k.startswith("_") for k in d["evidence"])          # the internal snapshot is not copied


def test_a_suspicion_is_not_described_as_confirmed(rig, db):
    rig.seed_history()
    rig.payment(0, "office_expenses", 90000, narration="Stationery")
    worker.run_once(db, "w", limit=500)
    f = db.query(AgentFinding).filter(AgentFinding.society_id == rig.sid, AgentFinding.finding_class != "confirmed_validation_failure").first()
    assert f is not None
    (r,) = _rows(db, rig.sid, finding_id=f.id, event_type="finding_detected")
    assert "not a proven error" in r.text and "confirmed rule failure" not in r.text


# 7. duplicate detection + 2. proposal remarks ---------------------------------------------------------------------

def test_a_proposal_remark_explains_why_what_affects_and_that_approval_is_needed(client, rig, db):
    v, f = _dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    rs = _rows(db, rig.sid, proposal_id=uuid.UUID(p["id"]))
    assert [r.event_type for r in rs] == ["proposal_created"]
    r = rs[0]
    assert r.source == "user" and r.actor_id == rig.admin["user"].id and r.finding_id == f.id
    assert f.title in r.text and p["title"] in r.text and "Approval is required" in r.text and "maker-checker" in r.text
    assert r.details["action_type"] == "cancel_voucher" and r.details["approval_required"] is True and r.details["impact"]
    assert r.details["ledgers"] and all(name in r.text for name in r.details["ledgers"])


def test_an_agent_prepared_proposal_is_remarked_as_the_agents(rig, db):
    rig.auto_corrections(True)
    _dup(rig, db)
    worker.run_once(db, "w", limit=500)
    p = db.query(AgentProposal).filter(AgentProposal.society_id == rig.sid).one()
    (r,) = _rows(db, rig.sid, proposal_id=p.id)
    assert r.source == "agent" and r.actor_id is None and r.details["prepared_by_agent"] is True
    assert "The agent prepared this itself" in r.text


# 3. approval / rejection -----------------------------------------------------------------------------------------

def test_rejection_is_remarked_with_actor_comment_and_time(client, rig, db):
    _, f = _dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    assert client.post(f"{API}/proposals/{p['id']}/reject", json={"reason": "it is genuine"}, headers=rig.chair["headers"]).status_code == 200
    r = _rows(db, rig.sid, proposal_id=uuid.UUID(p["id"]), event_type="proposal_rejected")[0]
    assert r.source == "user" and r.actor_id == rig.chair["user"].id and "it is genuine" in r.text
    assert r.details["comment"] == "it is genuine" and r.details["decided_at"] != "-"


# 4. + 12. executed remarks and accurate verification ---------------------------------------------------------------

def test_a_successful_correction_has_decision_execution_and_verification_remarks(client, rig, db):
    v, f = _dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    r = client.post(f"{API}/proposals/{p['id']}/approve", json={"confirm": True, "note": "yes dup"}, headers=rig.chair["headers"])
    assert r.status_code == 200 and r.json()["status"] == "EXECUTED"
    pid = uuid.UUID(p["id"])
    assert _types(db, rig.sid, proposal_id=pid) == ["proposal_created", "proposal_approved", "correction_executed", "correction_verified"]
    by = {x.event_type: x for x in _rows(db, rig.sid, proposal_id=pid)}
    assert by["proposal_approved"].actor_id == rig.chair["user"].id and "yes dup" in by["proposal_approved"].text
    ex = by["correction_executed"]
    assert ex.source == "correction" and ex.details["outcome"] == "executed" and ex.details["voucher_number"] == v.voucher_number
    assert ex.details["execution_reference"] == p["id"] and ex.details["before"]["is_cancelled"] is False
    ver = by["correction_verified"]
    assert ver.details["outcome"] == "verified" and ver.details["further_action_required"] is False
    assert "no longer detected" in ver.text
    db.refresh(v)
    assert v.is_cancelled                                              # the remark describes what really happened


def test_the_reversal_remark_names_the_mirror_journal(rig, db):
    from tests.accounts_agent.test_phase4_remaining import close_year_of, duplicate_pair
    a, b = duplicate_pair(rig)
    worker.drain(db, "w")
    f = db.query(AgentFinding).filter(AgentFinding.society_id == rig.sid, AgentFinding.rule_code == "R-DUP-02").first()
    close_year_of(rig, b)
    p = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    assert p.action_type == "reverse_voucher"
    proposals.approve_proposal(db, rig.sid, p.id, rig.chair["user"], None)
    ex = _rows(db, rig.sid, proposal_id=p.id, event_type="correction_executed")[0]
    assert ex.details["reversal_voucher"] and ex.details["reversal_voucher"] in ex.text


def test_verification_outcomes_are_not_all_reported_as_success(rig, db):
    v, f = _dup(rig, db)
    p = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    proposals.approve_proposal(db, rig.sid, p.id, rig.chair["user"], None)
    db.refresh(p)
    for i, (ver, outcome) in enumerate([({"finding_cleared": False, "remaining_rules": ["R-DUP-02"]}, "still_detected"),
                                       ({"finding_cleared": None, "verification_incomplete": True}, "verification_incomplete")]):
        p2 = AgentProposal(society_id=rig.sid, finding_id=f.id, action_type="cancel_voucher", status="EXECUTED",
                           voucher_fingerprint="x", title="t", explanation="e", before_values={}, decided_at=p.decided_at.replace(microsecond=i + 1))
        db.add(p2)
        db.flush()
        r = remarks.correction_verified(db, p2, ver)
        assert r.details["outcome"] == outcome and r.details["further_action_required"] is True
        assert r.text.startswith("Verification") and "Verified:" not in r.text and "No further action" not in r.text
    db.rollback()


# 5. failed correction ----------------------------------------------------------------------------------------------

def test_a_failed_correction_is_remarked_as_failed_and_leaves_no_success_remark(rig, db, monkeypatch):
    v, f = _dup(rig, db)
    p = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])

    def boom(self, *a, **k):
        raise HTTPException(409, "The financial year is closed")
    monkeypatch.setattr(AccountsService, "cancel_manual_voucher", boom)
    with pytest.raises(HTTPException):
        proposals.approve_proposal(db, rig.sid, p.id, rig.chair["user"], "go")
    db.expire_all()
    assert db.get(AgentProposal, p.id).status == "FAILED" and db.get(type(v), v.id).is_cancelled is False
    types = _types(db, rig.sid, proposal_id=p.id)
    assert "correction_executed" not in types and "correction_verified" not in types      # rolled back with the change
    assert types == ["proposal_created", "proposal_approved", "correction_failed"]
    fail = _rows(db, rig.sid, proposal_id=p.id, event_type="correction_failed")[0]
    assert fail.details["outcome"] == "failed" and fail.details["books_changed"] is False
    assert "financial year is closed" in fail.text and "No books were changed" in fail.text and fail.details["further_action_required"]


# 6. + 7. stale and duplicate no longer holds ------------------------------------------------------------------------

def test_a_stale_proposal_is_remarked_with_the_reason(client, rig, db):
    v, f = _dup(rig, db)
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    v.narration = "edited after the proposal"
    db.commit()
    assert client.post(f"{API}/proposals/{p['id']}/approve", json={"confirm": True}, headers=rig.chair["headers"]).status_code == 409
    r = _rows(db, rig.sid, proposal_id=uuid.UUID(p["id"]), event_type="proposal_stale")[0]
    assert "changed after this proposal" in r.text and r.details["applied"] is False and r.actor_id == rig.chair["user"].id


def test_twin_cancellation_remarks_the_stale_duplicate_proposal_and_the_closed_finding(client, rig, db):
    from tests.accounts_agent.test_api_security import _legacy_finding_on_first, _pair
    first, second = _pair(rig, db)
    f2 = db.query(AgentFinding).filter(AgentFinding.voucher_id == second.id, AgentFinding.rule_code == "R-DUP-02").one()
    f1 = _legacy_finding_on_first(rig, db, first, second)
    p2 = client.post(f"{API}/findings/{f2.id}/proposals", headers=rig.admin["headers"]).json()
    p1 = client.post(f"{API}/findings/{f1.id}/proposals", headers=rig.admin["headers"]).json()
    assert client.post(f"{API}/proposals/{p2['id']}/approve", json={"confirm": True}, headers=rig.chair["headers"]).status_code == 200
    worker.run_once(db, "w", limit=500)
    stale = _rows(db, rig.sid, proposal_id=uuid.UUID(p1["id"]), event_type="proposal_stale")
    assert len(stale) == 1 and stale[0].details["duplicate_no_longer_holds"] is True
    assert "finding_auto_resolved" in _types(db, rig.sid, finding_id=f1.id)


def test_a_duplicate_that_no_longer_holds_at_approval_is_remarked(client, rig, db):
    from tests.accounts_agent.test_api_security import _legacy_finding_on_first, _pair
    first, second = _pair(rig, db)
    f2 = db.query(AgentFinding).filter(AgentFinding.voucher_id == second.id, AgentFinding.rule_code == "R-DUP-02").one()
    f1 = _legacy_finding_on_first(rig, db, first, second)
    p2 = client.post(f"{API}/findings/{f2.id}/proposals", headers=rig.admin["headers"]).json()
    p1 = client.post(f"{API}/findings/{f1.id}/proposals", headers=rig.admin["headers"]).json()
    client.post(f"{API}/proposals/{p2['id']}/approve", json={"confirm": True}, headers=rig.chair["headers"])
    assert client.post(f"{API}/proposals/{p1['id']}/approve", json={"confirm": True}, headers=rig.chair["headers"]).status_code == 409
    r = _rows(db, rig.sid, proposal_id=uuid.UUID(p1["id"]), event_type="proposal_stale")[0]
    assert r.details["duplicate_no_longer_holds"] is True and "no longer a duplicate" in r.text


# approval missing / blocked --------------------------------------------------------------------------------------

def test_a_blocked_approval_is_remarked_and_changes_nothing(rig, db):
    v, f = _dup(rig, db)
    p = proposals.create_proposal(db, rig.sid, f.id, rig.chair["user"])
    with pytest.raises(HTTPException) as e:
        proposals.approve_proposal(db, rig.sid, p.id, rig.manager["user"], None)       # the voucher's own maker
    assert e.value.status_code == 403
    (r,) = _rows(db, rig.sid, proposal_id=p.id, event_type="approval_refused")
    assert r.actor_id == rig.manager["user"].id and r.details["reason"] == "approver_is_voucher_maker" and "Nothing was changed" in r.text
    assert db.get(AgentProposal, p.id).status == "PENDING" and not db.get(type(v), v.id).is_cancelled


# 8. + 9. isolation and authorisation -------------------------------------------------------------------------------

def test_remarks_are_society_isolated_and_read_only(client, db):
    a, b = Rig(db, "rmkA"), Rig(db, "rmkB")
    fs = {}
    for r in (a, b):
        _, fs[r.sid] = _dup(r, db)
    fa, fb = fs[a.sid], fs[b.sid]
    mine = client.get(f"{API}/findings/{fa.id}/remarks", headers=a.admin["headers"])
    assert mine.status_code == 200 and mine.json() and all(x["finding_id"] == str(fa.id) for x in mine.json())
    assert client.get(f"{API}/findings/{fb.id}/remarks", headers=a.admin["headers"]).status_code == 404
    assert client.get(f"{API}/findings/{fb.id}", headers=a.admin["headers"]).status_code == 404
    assert client.get(f"{API}/findings/{fb.id}/remarks", params={"society_id": str(b.sid)}, headers=a.admin["headers"]).status_code == 403
    pb = client.post(f"{API}/findings/{fb.id}/proposals", headers=b.admin["headers"]).json()
    assert client.get(f"{API}/proposals/{pb['id']}", headers=a.admin["headers"]).status_code == 404
    body = client.get(f"{API}/proposals/{pb['id']}", headers=b.admin["headers"]).json()
    assert [x["event_type"] for x in body["remarks"]] == ["proposal_created"]
    assert {r.society_id for r in _rows(db, a.sid)} == {a.sid}
    for method in ("post", "put", "patch", "delete"):                                  # no way to write one through the API
        assert getattr(client, method)(f"{API}/findings/{fa.id}/remarks", headers=a.admin["headers"]).status_code in (404, 405)


def test_only_authorised_roles_can_read_remarks(client, rig, db):
    _, f = _dup(rig, db)
    assert client.get(f"{API}/findings/{f.id}/remarks").status_code in (401, 403)
    res = make_user(db, "res@rmk.com", role="Resident")
    res["user"].society_id = rig.sid
    db.commit()
    assert client.get(f"{API}/findings/{f.id}/remarks", headers=res["headers"]).status_code == 403
    assert client.get(f"{API}/findings/{f.id}/remarks", headers=rig.manager["headers"]).status_code == 200
    assert client.get(f"{API}/findings/{f.id}", headers=rig.manager["headers"]).json()["remarks"]


# 10. append-only -------------------------------------------------------------------------------------------------

def test_remarks_cannot_be_edited_or_deleted(rig, db):
    _, f = _dup(rig, db)
    r = _rows(db, rig.sid, finding_id=f.id)[0]
    original = r.text
    r.text = "rewritten"
    with pytest.raises(ValueError):
        db.flush()
    db.rollback()
    r = _rows(db, rig.sid, finding_id=f.id)[0]
    db.delete(r)
    with pytest.raises(ValueError):
        db.flush()
    db.rollback()
    assert _rows(db, rig.sid, finding_id=f.id)[0].text == original


def test_history_only_grows_and_is_ordered(client, rig, db):
    v, f = _dup(rig, db)
    seen = [r.id for r in _rows(db, rig.sid, finding_id=f.id)]
    p = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"]).json()
    client.post(f"{API}/proposals/{p['id']}/approve", json={"confirm": True}, headers=rig.chair["headers"])
    now = _rows(db, rig.sid, finding_id=f.id)
    assert [r.id for r in now][:len(seen)] == seen and len(now) > len(seen)
    types = [r.event_type for r in now]
    assert types[0] == "finding_detected" and types.index("proposal_created") < types.index("correction_executed") < types.index("correction_verified")


# 11. retry and duplicate protection ---------------------------------------------------------------------------------

def test_a_retried_step_does_not_write_the_remark_twice(rig, db):
    _, f = _dup(rig, db)
    assert remarks.finding_detected(db, f) is None                       # the same event again: a no-op
    db.commit()
    assert _types(db, rig.sid, finding_id=f.id).count("finding_detected") == 1
    # a requeued monitoring event re-analyses the voucher: still one remark per finding
    from app.modules.accounts_agent.models.agent import AgentEvent
    for e in db.query(AgentEvent).filter(AgentEvent.society_id == rig.sid):
        e.status = "pending"
    db.commit()
    worker.run_once(db, "w2", limit=500)
    assert _types(db, rig.sid, finding_id=f.id).count("finding_detected") == 1


def test_a_failure_then_a_later_success_gives_separate_remarks_and_keeps_history(rig, db, monkeypatch):
    v, f = _dup(rig, db)
    p1 = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])
    real = AccountsService.cancel_manual_voucher

    def boom(self, *a, **k):
        raise HTTPException(409, "temporary refusal")
    monkeypatch.setattr(AccountsService, "cancel_manual_voucher", boom)
    with pytest.raises(HTTPException):
        proposals.approve_proposal(db, rig.sid, p1.id, rig.chair["user"], None)
    monkeypatch.setattr(AccountsService, "cancel_manual_voucher", real)
    p2 = proposals.create_proposal(db, rig.sid, f.id, rig.admin["user"])         # the retry is a new proposal
    proposals.approve_proposal(db, rig.sid, p2.id, rig.chair["user"], None)
    all_ = _types(db, rig.sid, finding_id=f.id)
    assert all_.count("correction_failed") == 1 and all_.count("correction_executed") == 1 and all_.count("correction_verified") == 1
    assert _types(db, rig.sid, proposal_id=p1.id)[-1] == "correction_failed"        # the old failure is untouched
    assert db.get(type(v), v.id).is_cancelled is True


def test_a_remark_that_cannot_be_written_never_breaks_the_event(rig, db, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("remark store down")
    monkeypatch.setattr(remarks, "AgentRemark", broken)
    _, f = _dup(rig, db)                                                  # monitoring still created the finding
    assert f.status in ("NEW", "UNDER_REVIEW") and _rows(db, rig.sid, finding_id=f.id) == []
    assert remarks.add(db, rig.sid, "k", "finding_detected", "agent", "t") is None


def test_unknown_event_types_and_sources_are_programming_errors(rig, db):
    with pytest.raises(ValueError):
        remarks.add(db, rig.sid, "k1", "made_up", "agent", "t")
    with pytest.raises(ValueError):
        remarks.add(db, rig.sid, "k2", "finding_detected", "llm", "t")


def test_finding_review_comment_is_remarked(client, rig, db):
    _, f = _dup(rig, db)
    r = client.post(f"{API}/findings/{f.id}/review", json={"status": "IGNORED", "note": "approved by the committee"}, headers=rig.admin["headers"])
    assert r.status_code == 200
    rm = _rows(db, rig.sid, finding_id=f.id, event_type="finding_reviewed")[0]
    assert rm.source == "user" and rm.actor_id == rig.admin["user"].id and "approved by the committee" in rm.text
