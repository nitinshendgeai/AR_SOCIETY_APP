"""Draft an Entry on a real PostgreSQL: simultaneous identical Saves make ONE voucher, different references stay two, and a
failure part-way through a Save can be retried without a second voucher. Skipped unless AGENT_TEST_PG_URL names a
THROWAWAY database (see test_phase2_reliability_pg)."""
import threading
import time
import uuid

import pytest
from sqlalchemy.orm import Session

from app.models.user import User
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent.assist import entries
from app.modules.accounts_agent.models.agent import AgentEntryDraft
from app.modules.accounts_agent.services import audit
from app.modules.accounts_agent.services.engine import get_settings
from tests.accounts_agent.legal_helpers import LRig
from tests.accounts_agent.test_phase2_reliability_pg import PG, db, pg  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


def body(rig, **kw):
    return {"amount": "4200", "ledger_id": rig.chart["office_expenses"].id, "voucher_date": rig.today,
            "narration": "Printer ink refill", **kw}


def save_in_threads(pg, rig, bodies, slow=0.0):
    """Each body is saved by its own thread with its own session, all released at the same moment."""
    uid, sid = rig.admin["user"].id, rig.sid
    gate, results, errors = threading.Barrier(len(bodies)), [], []

    def run(b):
        with Session(pg) as s:
            try:
                gate.wait(10)
                out = entries.draft(s, sid, s.get(User, uid), b, get_settings(s, sid), save=True)
                results.append(out)
            except Exception as e:  # noqa: BLE001
                errors.append(e)
    ts = [threading.Thread(target=run, args=(b,)) for b in bodies]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    return results, errors


@pytest.fixture
def slow_check(monkeypatch):
    """Widen the window between "is there already such a voucher?" and "create it", as a busy server does."""
    real = entries._same_draft_just_saved

    def slowed(*a, **kw):
        found = real(*a, **kw)
        time.sleep(0.4)
        return found
    monkeypatch.setattr(entries, "_same_draft_just_saved", slowed)


def count(db, rig):
    db.expire_all()
    return db.query(Voucher).filter(Voucher.society_id == rig.sid).count()


def test_simultaneous_identical_saves_make_one_voucher(pg, db, slow_check):
    rig = LRig(db, "epg1")
    results, errors = save_in_threads(pg, rig, [body(rig)] * 4)
    assert not errors, errors
    assert len({r["voucher_id"] for r in results}) == 1
    assert count(db, rig) == 1
    assert db.query(AgentEntryDraft).filter(AgentEntryDraft.society_id == rig.sid).count() == 1
    assert sorted(bool(r.get("already_saved")) for r in results) == [False, True, True, True]


def test_simultaneous_saves_with_different_references_are_two_transactions(pg, db, slow_check):
    rig = LRig(db, "epg2")
    results, errors = save_in_threads(pg, rig, [body(rig, reference="INV-1"), body(rig, reference="INV-2")])
    assert not errors, errors
    assert len({r["voucher_id"] for r in results}) == 2 and count(db, rig) == 2
    assert all(not r.get("already_saved") for r in results)


def test_simultaneous_saves_by_two_people_are_not_merged(pg, db, slow_check):
    rig = LRig(db, "epg3")
    gate, out = threading.Barrier(2), []

    def run(login):
        with Session(pg) as s:
            gate.wait(10)
            out.append(entries.draft(s, rig.sid, s.get(User, login["user"].id), body(rig), get_settings(s, rig.sid), save=True))
    ts = [threading.Thread(target=run, args=(l,)) for l in (rig.admin, rig.manager)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert len({r["voucher_id"] for r in out}) == 2                   # two makers: two vouchers, each with its duplicate warning
    assert count(db, rig) == 2


def test_a_failure_after_the_voucher_is_saved_is_retried_without_a_second_voucher(pg, db, monkeypatch):
    rig = LRig(db, "epg4")
    uid, sid = rig.admin["user"].id, rig.sid
    real = audit.record
    state = {"fail": True}

    def flaky(*a, **kw):
        if state["fail"]:
            raise RuntimeError("audit store unavailable")
        return real(*a, **kw)
    monkeypatch.setattr(audit, "record", flaky)
    with Session(pg) as s:
        with pytest.raises(RuntimeError):
            entries.draft(s, sid, s.get(User, uid), body(rig), get_settings(s, sid), save=True)
    assert count(db, rig) == 1                                        # the pending voucher exists; nothing was posted
    db.expire_all()
    assert db.query(AgentEntryDraft).filter(AgentEntryDraft.society_id == sid).count() == 0
    state["fail"] = False
    with Session(pg) as s:                                            # the person taps Save again
        again = entries.draft(s, sid, s.get(User, uid), body(rig), get_settings(s, sid), save=True)
    assert again["saved"] and again["already_saved"] is True and count(db, rig) == 1
    db.expire_all()
    rec = db.query(AgentEntryDraft).filter(AgentEntryDraft.voucher_id == uuid.UUID(again["voucher_id"])).all()
    assert len(rec) == 1                                              # the approver's record is completed on the retry
    assert db.query(Voucher).filter(Voucher.society_id == sid).one().approval_status == "pending"


def test_a_failure_while_creating_the_voucher_leaves_nothing_and_a_retry_works(pg, db, monkeypatch):
    from app.modules.accounts.services.accounts_service import AccountsService
    rig = LRig(db, "epg5")
    uid, sid = rig.admin["user"].id, rig.sid
    real = AccountsService.build_voucher
    state = {"fail": True}

    def flaky(self, *a, **kw):
        if state["fail"]:
            raise RuntimeError("database went away")
        return real(self, *a, **kw)
    monkeypatch.setattr(AccountsService, "build_voucher", flaky)
    with Session(pg) as s:
        with pytest.raises(RuntimeError):
            entries.draft(s, sid, s.get(User, uid), body(rig), get_settings(s, sid), save=True)
    assert count(db, rig) == 0 and db.query(AgentEntryDraft).filter(AgentEntryDraft.society_id == sid).count() == 0
    state["fail"] = False
    with Session(pg) as s:
        ok = entries.draft(s, sid, s.get(User, uid), body(rig), get_settings(s, sid), save=True)
    assert ok["saved"] and not ok.get("already_saved") and count(db, rig) == 1
