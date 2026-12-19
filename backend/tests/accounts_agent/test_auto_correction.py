"""When the Accounts Agent is CERTAIN an entry is wrong it prepares the correction itself, for one person to approve. It
never changes the books on its own, never turns a suspicion into a correction, and the society can switch it off."""
import pytest

from app.models.notification import Notification
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent import worker
from app.modules.accounts_agent.models.agent import AgentAuditLog, AgentFinding, AgentProposal, AgentSettings
from app.modules.accounts_agent.services import notify, proposals
from app.modules.accounts_agent.services.engine import get_settings
from tests.accounts_agent.helpers import Rig
from tests.conftest import make_society

API = "/api/v1/accounts-agent"


@pytest.fixture
def rig(db):
    r = Rig(db, "autoc")
    r.auto_corrections(True)
    return r


def _duplicate(rig, db):
    """Two payments with the same date, lines and reference: a confirmed duplicate on the second."""
    ven = rig.vendor()
    rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    second = rig.payment(2, "security_charges", 25000, vendor=ven, reference="INV-1")
    worker.run_once(db, "w", limit=500)
    f = db.query(AgentFinding).filter(AgentFinding.voucher_id == second.id, AgentFinding.rule_code == "R-DUP-02").one()
    return second, f


def _proposals(db, f):
    return db.query(AgentProposal).filter(AgentProposal.finding_id == f.id).all()


def test_a_certain_duplicate_gets_its_correction_prepared_but_nothing_changes(rig, db):
    second, f = _duplicate(rig, db)
    p = _proposals(db, f)
    assert len(p) == 1
    p = p[0]
    assert p.status == "PENDING" and p.action_type == "cancel_voucher" and p.executable is True
    assert p.created_by is None                                           # prepared by the agent, not by a person
    assert p.explanation.startswith("The agent found this and prepared the correction")
    db.refresh(f)
    db.refresh(second)
    assert f.status == "UNDER_REVIEW"
    assert second.is_cancelled is False                                   # the books are untouched until a person approves
    log = (db.query(AgentAuditLog).filter(AgentAuditLog.entity_id == str(p.id), AgentAuditLog.action == "proposal_created").one())
    assert log.actor_id is None and log.details["prepared_by_agent"] is True


def test_the_approvers_are_told_once_with_the_finding_and_the_fix_together(rig, db):
    _, f = _duplicate(rig, db)
    p = _proposals(db, f)[0]
    ready = db.query(Notification).filter(Notification.module == notify.MODULE, Notification.entity_id == f"correction-ready:{p.id}").all()
    # Treasurer-first routing: this rig has no Committee Treasurer, and the Society Admin approved the voucher so cannot approve its
    # correction (maker-checker): the next authorised tier, the Chairman, is told, once.
    assert {n.user_id for n in ready} == {rig.chair["user"].id} and len(ready) == 1
    assert ready[0].extra_data["route"] == "chairman" and ready[0].extra_data["fallback_reason"] == "no_treasurer"
    assert all("correction ready" in n.title.lower() and p.title in n.body for n in ready)
    assert all(n.action_url == f"/accounts-agent/proposals/{p.id}" for n in ready)
    # not announced a second time as a bare finding
    assert db.query(Notification).filter(Notification.module == notify.MODULE, Notification.entity_id == f"finding:{f.id}").count() == 0


def test_one_person_approves_it_and_the_duplicate_is_cancelled(client, rig, db):
    second, f = _duplicate(rig, db)
    p = _proposals(db, f)[0]
    r = client.post(f"{API}/proposals/{p.id}/approve", json={"confirm": True}, headers=rig.chair["headers"])
    assert r.status_code == 200 and r.json()["status"] == "EXECUTED"
    db.refresh(second)
    assert second.is_cancelled is True
    db.refresh(f)
    assert f.status == "RESOLVED"
    again = client.post(f"{API}/proposals/{p.id}/approve", json={"confirm": True}, headers=rig.chair["headers"])
    assert again.status_code == 409                                       # one-shot, as for any proposal


def test_a_voucher_that_changed_since_is_not_corrected(client, rig, db):
    second, f = _duplicate(rig, db)
    p = _proposals(db, f)[0]
    second.narration = "edited after the agent prepared the correction"     # changed behind the proposal's back
    db.commit()
    r = client.post(f"{API}/proposals/{p.id}/approve", json={"confirm": True}, headers=rig.chair["headers"])
    assert r.status_code == 409
    db.refresh(second)
    assert second.is_cancelled is False
    assert db.get(AgentProposal, p.id).status == "STALE"


def test_a_suspicion_is_never_turned_into_a_correction(rig, db):
    rig.seed_history()
    rig.payment(1, "office_expenses", 90000, narration="Stationery")      # far above the usual: a statistical outlier
    worker.run_once(db, "w", limit=500)
    found = db.query(AgentFinding).filter(AgentFinding.society_id == rig.sid).all()
    assert found and all(f.finding_class != "confirmed_validation_failure" for f in found)
    assert db.query(AgentProposal).filter(AgentProposal.society_id == rig.sid).count() == 0
    assert all(f.status == "NEW" for f in found)                          # left for a person to look at
    # ...and a high-severity one is announced as a finding, the usual way (with no correction to announce)
    assert db.query(Notification).filter(Notification.module == notify.MODULE, Notification.entity_id.like("correction-ready:%")).count() == 0


def test_a_correction_is_prepared_once_and_a_decision_is_respected(client, rig, db):
    _, f = _duplicate(rig, db)
    assert worker.run_once(db, "w", limit=500)["claimed"] == 0
    assert len(_proposals(db, f)) == 1
    p = _proposals(db, f)[0]
    r = client.post(f"{API}/proposals/{p.id}/reject", json={"reason": "it is a genuine second payment"}, headers=rig.chair["headers"])
    assert r.status_code == 200
    db.refresh(f)
    f.status = "NEW"                                                      # even if the finding were reopened
    db.commit()
    assert proposals.auto_prepare_backlog(db) == 0
    assert len(_proposals(db, f)) == 1 and _proposals(db, f)[0].status == "REJECTED"


def test_a_finding_with_no_automatic_correction_is_left_alone(rig, db):
    second, _ = _duplicate(rig, db)
    f = AgentFinding(society_id=rig.sid, voucher_id=second.id, transaction_ref="X", category="debit_credit",
                     finding_class="confirmed_validation_failure", severity="HIGH", confidence=1.0, rule_code="R-BAL-03",
                     dedupe_key="R-BAL-03:x", title="Voucher has missing entries", explanation="x", status="NEW")
    db.add(f)
    db.commit()
    assert proposals.auto_prepare(db, rig.sid, [f]) == []                 # no correction can be derived: no error, no proposal
    db.refresh(f)
    assert f.status == "NEW" and _proposals(db, f) == []


def test_the_society_can_switch_it_off(client, rig, db):
    rig.auto_corrections(False)
    second, f = _duplicate(rig, db)
    assert _proposals(db, f) == []
    db.refresh(f)
    assert f.status == "NEW"
    assert db.query(Notification).filter(Notification.module == notify.MODULE, Notification.entity_id == f"finding:{f.id}").count() >= 1
    # the person can still ask for it
    r = client.post(f"{API}/findings/{f.id}/proposals", headers=rig.admin["headers"])
    assert r.status_code == 201


def test_switching_it_on_prepares_the_corrections_already_waiting(rig, db):
    rig.auto_corrections(False)
    _, f = _duplicate(rig, db)
    assert _proposals(db, f) == []
    rig.auto_corrections(True)
    assert proposals.auto_prepare_backlog(db) == 1
    assert len(_proposals(db, f)) == 1
    assert proposals.auto_prepare_backlog(db) == 0                        # once only
    assert worker.maintenance(db) >= 0 and len(_proposals(db, f)) == 1


def test_it_is_on_for_a_new_society_and_the_setting_is_in_the_api(client, rig, db):
    fresh = make_society(db, "Fresh Society")
    assert get_settings(db, fresh.id).auto_prepare_corrections is True
    h = rig.admin["headers"]
    assert client.get(f"{API}/settings", headers=h).json()["auto_prepare_corrections"] is True
    r = client.put(f"{API}/settings", json={"auto_prepare_corrections": False}, headers=h)
    assert r.status_code == 200 and r.json()["auto_prepare_corrections"] is False
    assert db.query(AgentSettings).filter(AgentSettings.society_id == rig.sid).one().auto_prepare_corrections is False
    assert client.put(f"{API}/settings", json={"auto_prepare_corrections": True}, headers=h).json()["auto_prepare_corrections"] is True
    mgr = rig.manager["headers"]
    assert client.put(f"{API}/settings", json={"auto_prepare_corrections": False}, headers=mgr).status_code == 403


def test_another_societys_findings_are_never_touched(rig, db):
    other = Rig(db, "autoc2")
    other.auto_corrections(True)
    _, f = _duplicate(rig, db)
    assert db.query(AgentProposal).filter(AgentProposal.society_id == other.sid).count() == 0
    assert all(p.society_id == rig.sid for p in _proposals(db, f))
