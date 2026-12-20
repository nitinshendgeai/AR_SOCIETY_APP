"""The assistant's conversation rules on a real PostgreSQL: owner-only access with real UUID columns, the unique
request id, and two simultaneous sends of the same question (row lock) answering exactly once. Skipped unless
AGENT_TEST_PG_URL names a THROWAWAY database."""
import os
import threading
import time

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
                out = service.send_message(s, s.get(User, uid), sid, cid, "How is monitoring?", "req-concurrent-1")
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
