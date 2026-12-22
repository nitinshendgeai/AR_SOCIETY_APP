"""The assistant's conversation rules on a real PostgreSQL: owner-only access with real UUID columns, the unique
request id, and two simultaneous sends of the same question (row lock) answering exactly once. Skipped unless
AGENT_TEST_PG_URL names a THROWAWAY database."""
import os
import threading
import time
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.user import User
from app.modules.accounts_agent.chat import guard, openai_client, service
from app.modules.accounts_agent.models.chat import AgentChatMessage
from tests.accounts_agent.chat_helpers import KEY, make_rig, say

PG = os.environ.get("AGENT_TEST_PG_URL")
pytestmark = pytest.mark.skipif(not PG, reason="AGENT_TEST_PG_URL not set")


@pytest.fixture(scope="module")
def pg():
    import app.models  # noqa: F401
    from app.core.rbac_seed import seed_form_definitions, seed_permission_definitions
    from app.db.base import Base
    engine_ = create_engine(PG)
    Base.metadata.drop_all(engine_)
    Base.metadata.create_all(engine_)
    with engine_.begin() as conn:
        seed_permission_definitions(conn)
        seed_form_definitions(conn)
    yield engine_
    Base.metadata.drop_all(engine_)
    engine_.dispose()


@pytest.fixture
def pgdb(pg):
    with Session(pg) as s:
        yield s


@pytest.fixture(autouse=True)
def ai(monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNTS_AGENT_AI_ENABLED", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", KEY)
    guard.reset_rate_limits()


def test_only_the_owner_reaches_a_conversation(pgdb):
    a, b = make_rig(pgdb, "pgcA"), make_rig(pgdb, "pgcB")
    conv = service.create_conversation(pgdb, a.manager["user"], a.sid)
    assert service.own_conversation(pgdb, a.manager["user"], a.sid, conv.id).id == conv.id
    for user, sid in ((a.admin["user"], a.sid), (b.manager["user"], b.sid), (b.manager["user"], a.sid)):
        with pytest.raises(HTTPException) as e:
            service.own_conversation(pgdb, user, sid, conv.id)
        assert e.value.status_code == 404
    assert service.list_conversations(pgdb, b.manager["user"], b.sid)["total"] == 0


def test_a_request_id_is_unique_per_conversation_and_role(pgdb):
    a = make_rig(pgdb, "pgcU")
    conv = service.create_conversation(pgdb, a.manager["user"], a.sid)
    mk = lambda: AgentChatMessage(conversation_id=conv.id, society_id=a.sid, user_id=a.manager["user"].id, role="user",  # noqa: E731
                                  content="q", status="ok", request_id="same-request-id")
    pgdb.add(mk())
    pgdb.commit()
    pgdb.add(mk())
    with pytest.raises(IntegrityError):
        pgdb.commit()
    pgdb.rollback()


def test_two_simultaneous_sends_of_one_question_are_answered_once(pg, pgdb, monkeypatch):
    a = make_rig(pgdb, "pgcC")
    conv = service.create_conversation(pgdb, a.manager["user"], a.sid)
    uid, sid, cid = a.manager["user"].id, a.sid, conv.id
    calls = []

    def slow(**kw):
        calls.append(1)
        time.sleep(0.6)
        return say("Answered once.")
    monkeypatch.setattr(openai_client, "respond", slow)
    results = []

    def send():
        with Session(pg) as s:
            try:
                out = service.send_message(s, s.get(User, uid), sid, cid, "Explain how monitoring is doing", "req-concurrent-1")
                results.append(("ok", out["repeated"]))
            except HTTPException as e:
                results.append(("http", e.status_code))
    ts = [threading.Thread(target=send) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(30) for t in ts]
    assert len(calls) == 1
    assert sorted(results) in ([("http", 409), ("ok", False)], [("ok", False), ("ok", True)])
    pgdb.expire_all()
    assert pgdb.query(AgentChatMessage).filter(AgentChatMessage.conversation_id == cid).count() == 2


def test_simultaneous_questions_cannot_spend_the_same_remaining_allowance(pg, pgdb, monkeypatch):
    """Two different questions, two conversations, one society with room for only one of them. The first reserves its
    share (committed, under a row lock); the second sees the reservation and is turned away. Exactly one provider call."""
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.models.chat import AgentChatConversation
    from app.modules.accounts_agent.services.engine import get_settings
    a = make_rig(pgdb, "pgcR")
    get_settings(pgdb, a.sid).ai_monthly_token_budget = 12_000          # a question may reserve up to 10,000
    pgdb.commit()
    convs = [service.create_conversation(pgdb, a.manager["user"], a.sid).id for _ in range(2)]
    uid, sid = a.manager["user"].id, a.sid
    calls = []

    def slow(**kw):
        calls.append(1)
        time.sleep(0.8)                                                 # long enough for the other question to arrive
        return say("Answered.", i=900, o=100)
    monkeypatch.setattr(openai_client, "respond", slow)
    results = []

    def send(cid, text):
        with Session(pg) as s:
            try:
                out = service.send_message(s, s.get(User, uid), sid, cid, text, f"req-res-{text[-1]}-0001")
                results.append(("answered" if out["ai_available"] else out["code"]))
            except HTTPException as e:
                results.append(("http", e.status_code))
            except Exception as e:  # noqa: BLE001 — a thread must report what went wrong, not vanish
                results.append(("error", repr(e)[:200]))
    ts = [threading.Thread(target=send, args=(convs[0], "Explain my open findings A")),
          threading.Thread(target=send, args=(convs[1], "Explain my open findings B"))]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert len(calls) == 1 and sorted(results) == ["answered", "over_budget"], results
    pgdb.expire_all()
    assert token_guard.reserved_tokens(pgdb, sid) == 0                  # the winner's reservation was replaced by its usage
    assert token_guard.spent_this_month(pgdb, sid) == 1_000
    assert sum(c.question_count for c in pgdb.query(AgentChatConversation).filter(AgentChatConversation.society_id == sid)) == 1


def test_simultaneous_usage_records_are_all_counted_even_for_the_months_first_row(pg, pgdb):
    """Eight answers finishing together, the first of the month for a society: no unique-key failure, no lost update."""
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.models.agent import AgentAiUsage
    a = make_rig(pgdb, "pgcU2")
    sid, n = a.sid, 8
    start = threading.Barrier(n)
    errors = []

    def record():
        with Session(pg) as s:
            try:
                start.wait(10)
                token_guard.record_call(s, sid, "chat", {"input_tokens": 100, "output_tokens": 10}, ok=True)
                token_guard.note(s, sid, "chat", "answered_locally")
                s.commit()
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e)[:200])
    ts = [threading.Thread(target=record) for _ in range(n)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert errors == []
    pgdb.expire_all()
    (row,) = pgdb.query(AgentAiUsage).filter(AgentAiUsage.society_id == sid, AgentAiUsage.feature == "chat").all()
    assert (row.ai_calls, row.input_tokens, row.output_tokens, row.answered_locally) == (n, 100 * n, 10 * n, n)


def test_a_chat_question_and_another_feature_cannot_spend_the_same_remaining_allowance(pg, pgdb, monkeypatch):
    """The assistant and a bye-law / entry / contract request share ONE allowance. One society with 8,000 tokens left; an
    entry reading holds 7,800 while it is sent. Whichever arrives first holds the remainder and the other is turned away,
    with exactly one provider request, and nothing is left held afterwards."""
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.services.engine import get_settings
    a = make_rig(pgdb, "pgcX")
    s0 = get_settings(pgdb, a.sid)
    s0.ai_monthly_token_budget = 8_000
    pgdb.commit()
    cid = service.create_conversation(pgdb, a.manager["user"], a.sid).id
    uid, sid = a.manager["user"].id, a.sid
    sent_by, results = [], []

    def slow_chat(**kw):
        sent_by.append("chat")
        time.sleep(0.8)
        return say("Answered.", i=900, o=100)
    monkeypatch.setattr(openai_client, "respond", slow_chat)

    def other_send():
        sent_by.append("entry_reading")
        time.sleep(0.8)
        return "parsed"

    def chat():
        with Session(pg) as s:
            try:
                out = service.send_message(s, s.get(User, uid), sid, cid, "Explain my open findings", "req-x-chat-0001")
                results.append(("chat", "answered" if out["ai_available"] else out["code"]))
            except Exception as e:  # noqa: BLE001
                results.append(("chat", "error " + repr(e)[:160]))

    def other():
        with Session(pg) as s:
            try:
                sent, _res, code, _msg = token_guard.reserved_call(
                    s, sid, get_settings(s, sid), "entry_reading", 1_000, other_send,
                    lambda: {"input_tokens": 700, "output_tokens": 90}, hold=7_800)
                results.append(("entry", "answered" if sent else code))
            except Exception as e:  # noqa: BLE001
                results.append(("entry", "error " + repr(e)[:160]))
    ts = [threading.Thread(target=chat), threading.Thread(target=other)]
    ts[0].start()
    time.sleep(0.15)                      # both orders are exercised across runs; the invariant must hold in either
    ts[1].start()
    [t.join(60) for t in ts]
    assert len(sent_by) == 1, (sent_by, results)
    assert sorted(r[1] for r in results) == ["answered", "over_budget"], results
    pgdb.expire_all()
    assert token_guard.reserved_tokens(pgdb, sid) == 0
    assert token_guard.spent_this_month(pgdb, sid) == (1_000 if sent_by == ["chat"] else 790)


def test_simultaneous_requests_of_every_feature_are_all_counted_and_leave_no_hold(pg, pgdb):
    """Twelve requests of three features at once, none of them the month's first row for its feature: no unique-key
    failure, no lost update, every hold released."""
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.models.agent import AgentAiUsage
    from app.modules.accounts_agent.services.engine import get_settings
    a = make_rig(pgdb, "pgcY")
    sid, n = a.sid, 12
    barrier = threading.Barrier(n)
    features = ["bylaw_answer", "entry_reading", "contract_review"]
    errors, refused = [], []

    def run(i):
        with Session(pg) as s:
            try:
                barrier.wait(10)
                sent, _r, code, _m = token_guard.reserved_call(
                    s, sid, get_settings(s, sid), features[i % 3], 500, lambda: (time.sleep(0.1), "x")[1],
                    lambda: {"input_tokens": 100, "output_tokens": 10}, hold=800)
                if not sent:
                    refused.append(code)
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e)[:200])
    ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert errors == [] and refused == []
    pgdb.expire_all()
    rows = {r.feature: r for r in pgdb.query(AgentAiUsage).filter(AgentAiUsage.society_id == sid).all()}
    assert {f: (rows[f].ai_calls, rows[f].input_tokens, rows[f].output_tokens) for f in features} == \
        {f: (4, 400, 40) for f in features}
    assert token_guard.reserved_tokens(pgdb, sid) == 0 and token_guard.spent_this_month(pgdb, sid) == 12 * 110


# ── reservation ownership on PostgreSQL: expiry, late and duplicate settlement, restart ─────────────────────────────

def _reserve(s, sid, feature="bylaw_answer", est=1_000, hold=2_000):
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.services.engine import get_settings
    held, code, _ = token_guard.reserve_call(s, sid, get_settings(s, sid), feature, est, hold)
    assert held is not None, code
    return held


def _status(pgdb, held):
    from app.modules.accounts_agent.models.agent import AgentAiReservation
    pgdb.expire_all()
    r = pgdb.get(AgentAiReservation, held.id)
    return r.status, r.tokens


def test_a_late_settlement_after_expiry_does_not_touch_the_reservation_that_replaced_it(pg, pgdb):
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.models.agent import AgentAiReservation
    from app.modules.accounts_agent.services.engine import get_settings
    a = make_rig(pgdb, "pgcL")
    sid = a.sid
    s0 = get_settings(pgdb, sid)
    s0.ai_monthly_token_budget = 3_000
    pgdb.commit()
    ra = _reserve(pgdb, sid)                                                          # 1. A reserves
    with Session(pg) as s:
        assert token_guard.reserve_call(s, sid, get_settings(s, sid), "entry_reading", 1_500, 2_000)[0] is None
    pgdb.get(AgentAiReservation, ra.id).expires_at = datetime.utcnow() - timedelta(seconds=1)    # 2. A expires
    pgdb.commit()
    with Session(pg) as s:                                                            # 3. B reserves the released allowance
        rb = _reserve(s, sid, "entry_reading", est=1_500)
    assert _status(pgdb, ra) == ("expired", 2_000) and _status(pgdb, rb) == ("held", 2_000)
    with Session(pg) as s:                                                            # 4. A completes late
        assert token_guard.settle_call(s, sid, "bylaw_answer", ra, {"input_tokens": 1_500, "output_tokens": 300}, ok=True)
    assert _status(pgdb, rb) == ("held", 2_000)                                       # 5. B is intact
    assert _status(pgdb, ra)[0] == "settled"
    assert token_guard.spent_this_month(pgdb, sid) == 1_800                           # 6. A's actual usage, once
    assert token_guard.reserved_tokens(pgdb, sid) == 2_000
    assert token_guard.remaining(pgdb, sid, get_settings(pgdb, sid))[0] == 0          # never negative
    with Session(pg) as s:
        assert token_guard.settle_call(s, sid, "entry_reading", rb, {"input_tokens": 100, "output_tokens": 10}, ok=True)
    assert token_guard.reserved_tokens(pgdb, sid) == 0 and token_guard.spent_this_month(pgdb, sid) == 1_910


def test_simultaneous_duplicate_settlements_record_the_usage_once(pg, pgdb):
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.models.agent import AgentAiUsage
    a = make_rig(pgdb, "pgcD")
    sid, n = a.sid, 6
    ra = _reserve(pgdb, sid)
    barrier, wins, errors = threading.Barrier(n), [], []

    def settle():
        with Session(pg) as s:
            try:
                barrier.wait(10)
                wins.append(token_guard.settle_call(s, sid, "bylaw_answer", ra, {"input_tokens": 700, "output_tokens": 90}, ok=True))
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e)[:200])
    ts = [threading.Thread(target=settle) for _ in range(n)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert errors == [] and sorted(wins) == [False] * (n - 1) + [True]
    pgdb.expire_all()
    (row,) = pgdb.query(AgentAiUsage).filter(AgentAiUsage.society_id == sid, AgentAiUsage.feature == "bylaw_answer").all()
    assert (row.ai_calls, row.input_tokens, row.output_tokens) == (1, 700, 90)
    assert token_guard.reserved_tokens(pgdb, sid) == 0


def test_concurrent_expiry_and_settlement_never_lose_or_double_the_usage(pg, pgdb):
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.models.agent import AgentAiReservation, AgentAiUsage
    a = make_rig(pgdb, "pgcE")
    sid, rounds = a.sid, 15
    errors = []
    for _ in range(rounds):
        r = _reserve(pgdb, sid)
        pgdb.get(AgentAiReservation, r.id).expires_at = datetime.utcnow() - timedelta(seconds=1)
        pgdb.commit()
        barrier = threading.Barrier(2)

        def expire():
            with Session(pg) as s:
                try:
                    barrier.wait(10)
                    token_guard.expire_stale(s, sid)
                    s.commit()
                except Exception as e:  # noqa: BLE001
                    errors.append(repr(e)[:200])

        def settle():
            with Session(pg) as s:
                try:
                    barrier.wait(10)
                    token_guard.settle_call(s, sid, "bylaw_answer", r, {"input_tokens": 100, "output_tokens": 10}, ok=True)
                except Exception as e:  # noqa: BLE001
                    errors.append(repr(e)[:200])
        ts = [threading.Thread(target=expire), threading.Thread(target=settle)]
        [t.start() for t in ts]
        [t.join(60) for t in ts]
        assert _status(pgdb, r)[0] == "settled"                       # whichever ran first, the settlement wins its own row
    assert errors == []
    pgdb.expire_all()
    (row,) = pgdb.query(AgentAiUsage).filter(AgentAiUsage.society_id == sid, AgentAiUsage.feature == "bylaw_answer").all()
    assert (row.ai_calls, row.input_tokens, row.output_tokens) == (rounds, 100 * rounds, 10 * rounds)


def test_a_reservation_survives_a_process_restart_and_settles_once(pg, pgdb):
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.models.agent import AgentAiReservation
    a = make_rig(pgdb, "pgcS")
    sid = a.sid
    engine1 = create_engine(PG)                                       # "process 1"
    with Session(engine1) as s:
        held = _reserve(s, sid, hold=4_000)
    engine1.dispose()                                                 # it dies; nothing in memory survives
    engine2 = create_engine(PG)                                       # "process 2"
    with Session(engine2) as s:
        assert token_guard.reserved_tokens(s, sid) == 4_000           # the hold is durable and visible
        assert s.get(AgentAiReservation, held.id).status == "held"
        assert token_guard.settle_call(s, sid, "bylaw_answer", held, {"input_tokens": 300, "output_tokens": 30}, ok=True)
        assert token_guard.settle_call(s, sid, "bylaw_answer", held, {"input_tokens": 300, "output_tokens": 30}, ok=True) is False
    engine2.dispose()
    assert token_guard.reserved_tokens(pgdb, sid) == 0 and token_guard.spent_this_month(pgdb, sid) == 330


def test_a_crashed_request_never_settles_and_its_hold_lapses_for_others(pg, pgdb):
    from app.modules.accounts_agent.assist import token_guard
    from app.modules.accounts_agent.models.agent import AgentAiReservation
    from app.modules.accounts_agent.services.engine import get_settings
    a = make_rig(pgdb, "pgcK")
    sid = a.sid
    get_settings(pgdb, sid).ai_monthly_token_budget = 3_000
    pgdb.commit()
    dead = _reserve(pgdb, sid)
    pgdb.get(AgentAiReservation, dead.id).expires_at = datetime.utcnow() - timedelta(seconds=1)
    pgdb.commit()
    alive = _reserve(pgdb, sid, "contract_review", est=1_500)
    assert _status(pgdb, dead)[0] == "expired" and _status(pgdb, alive)[0] == "held"
    assert token_guard.spent_this_month(pgdb, sid) == 0               # the crashed request charged nothing
