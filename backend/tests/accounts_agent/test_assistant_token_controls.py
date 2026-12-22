"""Local-first answers and token controls of the Accounts Agent assistant.

The provider is never contacted: `openai_client.respond` is a script (see chat_helpers). What is proved here:
* a plain question about the agent's own records is answered from those records, with the provider never called and zero
  tokens recorded; anything that needs reasoning goes to the provider only AFTER local retrieval;
* actual provider usage (every tool round, and a failed attempt's partial usage) is recorded monthly and per conversation;
* the per-question limits (input, output added up over rounds, total), the per-conversation limits (30,000 tokens, 20
  questions) and the monthly allowance are enforced by the server;
* the 75 / 90 / 100 % warnings are queued once each; a held reservation counts against the allowance."""
import json
from datetime import date, datetime, timedelta
from uuid import UUID

import pytest

from app.core.config import settings
from app.models.society import AccountStatus
from app.modules.accounts_agent.assist import token_guard
from app.modules.accounts_agent.chat import limits, openai_client, service, tools
from app.modules.accounts_agent.chat.openai_client import ProviderError
from app.modules.accounts_agent.models.agent import AgentAiUsage, AgentNotificationJob
from app.modules.accounts_agent.models.chat import AgentChatConversation, AgentChatMessage
from app.modules.accounts_agent.services import notify
from app.modules.accounts_agent.services.engine import get_settings
from tests.accounts_agent import test_knowledge_base as kb
from tests.accounts_agent.chat_helpers import API, KEY, ai_on, ask, call, finding, make_rig, proposal, say, start  # noqa: F401


@pytest.fixture
def rig(db):
    return make_rig(db, "tc")


@pytest.fixture
def two(db):
    return make_rig(db, "tcA"), make_rig(db, "tcB")


def conv_of(db, cid):
    db.expire_all()
    return db.get(AgentChatConversation, UUID(cid))


def answer(r):
    return r.json()["assistant_message"]


def chat_usage(db, rig):
    rows = db.query(AgentAiUsage).filter(AgentAiUsage.society_id == rig.sid, AgentAiUsage.feature == "chat").all()
    return (sum(r.ai_calls for r in rows), sum(r.input_tokens for r in rows), sum(r.output_tokens for r in rows),
            sum(r.answered_locally for r in rows))


def budget(db, rig, tokens):
    get_settings(db, rig.sid).ai_monthly_token_budget = tokens
    db.commit()


# ── local-first: no provider call, no tokens ─────────────────────────────────────────────────────────────────────

def test_monitoring_status_is_answered_locally(client, rig, db, ai_on):
    m = answer(ask(client, rig, start(client, rig), "What is our monitoring status?"))
    assert ai_on.calls == 0 and "Monitoring status:" in m["content"] and "Compliance scan" in m["content"]
    assert m["answered_by"] == "local" and m["model"] == "local" and m["total_tokens"] == 0
    assert m["status"] == "ok"


def test_open_finding_counts_are_answered_locally(client, rig, db, ai_on):
    finding(db, rig), finding(db, rig, title="Another")
    m = answer(ask(client, rig, start(client, rig), "How many open findings do we have?"))
    assert ai_on.calls == 0 and "Open findings: 2" in m["content"]


def test_listing_proposals_is_answered_locally(client, rig, db, ai_on):
    p = proposal(db, rig, finding(db, rig))
    m = answer(ask(client, rig, start(client, rig), "Show pending proposals."))
    assert ai_on.calls == 0 and "Cancel the duplicate voucher" in m["content"] and "1 proposal(s) match" in m["content"]
    assert [r["type"] for r in m["references"]] == ["proposal"] and m["references"][0]["id"] == str(p.id)


def test_listing_findings_is_answered_locally(client, rig, db, ai_on):
    finding(db, rig, title="Duplicate payment suspected")
    m = answer(ask(client, rig, start(client, rig), "List the critical and high findings"))
    assert ai_on.calls == 0 and "Duplicate payment suspected" in m["content"]


def test_the_auto_correction_setting_is_answered_locally(client, rig, db, ai_on):
    m = answer(ask(client, rig, start(client, rig), "Is automatic correction enabled?"))
    assert ai_on.calls == 0 and "Automatic correction is effectively" in m["content"] and "requeue_event" in m["content"]


def test_a_finding_by_id_is_answered_locally_with_its_references(client, rig, db, ai_on):
    f = finding(db, rig)
    m = answer(ask(client, rig, start(client, rig), f"What happened to finding ID {f.id}?"))
    assert ai_on.calls == 0 and "Duplicate payment suspected" in m["content"]
    assert "Two payments with the same reference." in m["content"]
    assert m["references"] == [{"type": "finding", "id": str(f.id), "label": "Duplicate payment suspected"}]


def test_a_proposal_by_id_is_answered_locally(client, rig, db, ai_on):
    p = proposal(db, rig, finding(db, rig))
    m = answer(ask(client, rig, start(client, rig), f"Show proposal {p.id}"))
    assert ai_on.calls == 0 and "Cancel the duplicate voucher" in m["content"] and "PENDING" in m["content"]


def test_notification_status_uses_the_local_service_and_respects_the_role(client, rig, db, ai_on):
    notify._send(db, rig.sid, "Secret alert title", "Secret alert body", "t:1")
    db.commit()
    a = answer(ask(client, rig, start(client, rig, "admin"), "Show notification delivery status.", who="admin"))
    assert ai_on.calls == 0 and "Alert jobs:" in a["content"] and "Secret alert" not in a["content"]
    mgr = answer(ask(client, rig, start(client, rig), "Show notification delivery status."))
    assert ai_on.calls == 0 and "admin and committee members only" in mgr["content"] and "Alert jobs" not in mgr["content"]


def test_the_monthly_ai_usage_is_answered_locally(client, rig, db, ai_on):
    out = ask(client, rig, start(client, rig), "What is our monthly AI usage?").json()
    assert ai_on.calls == 0 and "AI allowance this period: 0 of 300,000 tokens used" in out["assistant_message"]["content"]
    assert "get_ai_usage" in [t for t in db.query(AgentChatMessage).filter(AgentChatMessage.role == "assistant").one().sources["tools"]]


def test_local_answers_consume_zero_tokens_and_are_counted_as_local(client, rig, db, ai_on):
    cid = start(client, rig)
    for q in ("What is our monitoring status?", "How many open findings do we have?", "Show pending proposals."):
        m = answer(ask(client, rig, cid, q))
        assert (m["input_tokens"], m["output_tokens"], m["total_tokens"]) == (0, 0, 0)
    assert ai_on.calls == 0
    calls, tin, tout, local = chat_usage(db, rig)
    assert (calls, tin, tout, local) == (0, 0, 0, 3)
    c = conv_of(db, cid)
    assert (c.question_count, c.local_answers, c.ai_answers, c.input_tokens, c.output_tokens) == (3, 3, 0, 0, 0)
    assert token_guard.spent_this_month(db, rig.sid) == 0


def test_another_societys_finding_is_not_found_locally_either(client, two, db, ai_on):
    a, b = two
    foreign = finding(db, b, title="B-ONLY SECRET TITLE")
    m = answer(ask(client, a, start(client, a), f"What happened to finding ID {foreign.id}?"))
    assert ai_on.calls == 0 and "No such finding in this society" in m["content"] and "B-ONLY" not in m["content"]
    assert m["references"] == []


@pytest.mark.parametrize("text", [
    "Explain why finding was raised and what the bye-laws say",
    "How many open findings do we have and what does bye-law 5 say?",
    "Compare the two payment scenarios for the security vendor",
    "Why is monitoring status degraded?",
    "What should we do about the open findings?",
    "Explain my open findings"])
def test_questions_that_need_reasoning_go_to_the_provider(client, rig, db, ai_on, text):
    ai_on.then(say("An explanation."))
    out = answer(ask(client, rig, start(client, rig), text))
    assert ai_on.calls == 1 and out["answered_by"] == "ai" and out["model"] == "test-model"


def test_local_answers_work_when_ai_is_off_not_in_the_plan_or_over_budget(client, db, monkeypatch):
    monkeypatch.setattr(openai_client, "respond", lambda **k: pytest.fail("the provider must not be called"))
    off = make_rig(db, "tcOff")
    monkeypatch.setattr(settings, "ACCOUNTS_AGENT_AI_ENABLED", False)
    assert "Monitoring status:" in answer(ask(client, off, start(client, off), "What is our monitoring status?"))["content"]
    monkeypatch.setattr(settings, "ACCOUNTS_AGENT_AI_ENABLED", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", KEY)
    starter = make_rig(db, "tcS", plan="starter")
    assert "Open findings:" in answer(ask(client, starter, start(client, starter), "How many open findings do we have?"))["content"]
    spent = make_rig(db, "tcB0")
    budget(db, spent, 0)
    assert "proposal" in answer(ask(client, spent, start(client, spent), "Show pending proposals."))["content"].lower()
    out = ask(client, spent, start(client, spent), "Explain my open findings").json()      # the provider path IS closed
    assert out["ai_available"] is False and out["code"] == "over_budget"


# ── the provider only after local retrieval ──────────────────────────────────────────────────────────────────────

def test_a_complex_explanation_calls_the_provider_only_after_local_retrieval(client, rig, db, ai_on, monkeypatch):
    order = []
    real_search = tools.search_approved_knowledge
    monkeypatch.setattr(tools, "search_approved_knowledge", lambda c, a: (order.append("retrieve"), real_search(c, a))[1])
    inner = ai_on
    monkeypatch.setattr(openai_client, "respond", lambda **kw: (order.append("provider"), inner(**kw))[1])
    ai_on.then(say("These two findings together suggest a duplicated vendor invoice."))
    finding(db, rig), finding(db, rig, title="Second")
    out = answer(ask(client, rig, start(client, rig), "Explain how these two findings relate to each other"))
    assert order[:2] == ["retrieve", "provider"] and out["answered_by"] == "ai"


def test_a_bye_law_interpretation_uses_the_approved_knowledge(client, rig, db, ai_on):
    d = kb._upload(client, rig, "# Vendor payment policy\n## 3. Approval limits\nAny vendor payment above fifty thousand rupees "
                                "needs approval from two committee members before release.\n", title="Vendor payment policy")
    assert kb._approve(client, rig, d).status_code == 200
    ai_on.then(say("The society's policy asks for two committee approvals above ₹50,000 [K1]."))
    out = answer(ask(client, rig, start(client, rig), "What does the vendor payment above fifty thousand rule mean for us?"))
    assert ai_on.calls == 1 and "<reference_data>" in ai_on.last_input_text()
    assert [c["document_title"] for c in out["citations"]] == ["Vendor payment policy"]


# ── actual usage: recorded, accumulated across rounds, kept on failure ───────────────────────────────────────────

def test_actual_input_and_output_tokens_are_recorded_with_the_estimate(client, rig, db, ai_on):
    ai_on.then(say("Done.", i=700, o=90))
    cid = start(client, rig)
    out = ask(client, rig, cid, "Explain my open findings").json()
    m = out["assistant_message"]
    assert (m["input_tokens"], m["output_tokens"], m["total_tokens"]) == (700, 90, 790)
    assert chat_usage(db, rig)[:3] == (1, 700, 90)
    c = conv_of(db, cid)
    assert (c.input_tokens, c.output_tokens, c.ai_answers, c.question_count, c.local_answers) == (700, 90, 1, 1, 0)
    row = db.query(AgentChatMessage).filter(AgentChatMessage.role == "assistant").one()
    assert row.sources["usage"]["estimated_input"] > 0 and row.sources["usage"]["rounds"] == 1
    u = out["usage"]
    assert u["last_answer"]["tokens"] == 790 and u["last_answer"]["source"] == "ai" and u["last_answer"]["estimated_input_tokens"] > 0
    assert u["conversation"]["tokens"] == 790 and u["conversation"]["remaining_tokens"] == 30_000 - 790
    assert u["monthly"]["spent"] == 790 and u["monthly"]["budget"] == 300_000 and u["monthly"]["remaining"] == 300_000 - 790


def test_a_local_answer_after_an_ai_answer_shows_zero_for_the_latest_answer(client, rig, db, ai_on):
    ai_on.then(say("Done.", i=500, o=50))
    cid = start(client, rig)
    ask(client, rig, cid, "Explain my open findings")
    u = ask(client, rig, cid, "What is our monitoring status?").json()["usage"]
    assert u["last_answer"]["tokens"] == 0 and u["last_answer"]["source"] == "local"
    assert u["monthly"]["spent"] == 550 and u["conversation"]["local_answers"] == 1 and u["conversation"]["ai_answers"] == 1


def test_several_tool_rounds_accumulate_their_usage(client, rig, db, ai_on):
    ai_on.then(call("get_accounts_agent_status", i=100, o=20), call("get_monitoring_summary", i=150, o=30), say("Final.", i=200, o=50))
    cid = start(client, rig)
    m = answer(ask(client, rig, cid, "Explain how monitoring is doing overall"))
    assert (m["input_tokens"], m["output_tokens"]) == (450, 100) and ai_on.calls == 3
    assert chat_usage(db, rig)[:3] == (1, 450, 100)
    c = conv_of(db, cid)
    assert (c.input_tokens, c.output_tokens) == (450, 100)


def test_a_provider_failure_keeps_what_was_used_and_leaves_the_conversation_intact(client, rig, db, ai_on):
    ai_on.then(call("get_accounts_agent_status", i=100, o=20), ProviderError("unavailable"))
    cid = start(client, rig)
    ask(client, rig, cid, "Explain how monitoring is doing", rid="req-fail-0001", expect=503)
    c = conv_of(db, cid)
    assert (c.input_tokens, c.output_tokens, c.ai_answers, c.question_count) == (100, 20, 0, 1)
    assert chat_usage(db, rig)[:3] == (1, 100, 20)                                        # the partial usage is counted
    msgs = db.query(AgentChatMessage).filter(AgentChatMessage.conversation_id == c.id).all()
    assert [(m.role, m.status) for m in msgs] == [("user", "failed")]                     # no half answer
    assert all(m.reserved_tokens is None and m.reserved_until is None for m in msgs)       # the reservation is released
    ai_on.then(say("Fine now.", i=300, o=40))
    ok = ask(client, rig, cid, "Explain how monitoring is doing", rid="req-fail-0001").json()
    assert ok["assistant_message"]["content"] == "Fine now."
    c = conv_of(db, cid)
    assert (c.question_count, c.ai_answers, c.input_tokens, c.output_tokens) == (1, 1, 400, 60)   # a retry is not a new question
    contents = [m["content"] for m in client.get(f"{API}/conversations/{cid}", headers=rig.manager["headers"]).json()["messages"]]
    assert contents == ["Explain how monitoring is doing", "Fine now."]


# ── per-question limits ──────────────────────────────────────────────────────────────────────────────────────────

def test_output_is_limited_across_all_rounds_not_per_request(client, rig, db, ai_on):
    ai_on.then(call("get_accounts_agent_status", i=100, o=700), call("get_monitoring_summary", i=100, o=700),
               say("Final.", i=100, o=500))
    answer(ask(client, rig, start(client, rig), "Explain how monitoring is doing overall"))
    caps = [r["max_output_tokens"] for r in ai_on.requests]
    assert caps == [1200, 1200, 600]                      # 2,000 in all, less the 1,400 already produced


def test_a_question_stops_when_the_output_limit_is_reached(client, rig, db, ai_on, monkeypatch):
    monkeypatch.setattr(settings, "CHAT_MAX_OUTPUT_TOKENS_PER_QUESTION", 150)
    ai_on.then(call("get_accounts_agent_status", i=100, o=100), say("never asked"))
    m = answer(ask(client, rig, start(client, rig), "Explain how monitoring is doing overall"))
    assert ai_on.calls == 1 and ai_on.requests[0]["max_output_tokens"] == 150
    assert m["content"] == service.LIMIT_TEXT and (m["input_tokens"], m["output_tokens"]) == (100, 100)


def test_a_question_stops_when_the_total_limit_is_reached(client, rig, db, ai_on, monkeypatch):
    monkeypatch.setattr(settings, "CHAT_MAX_TOKENS_PER_QUESTION", 4000)
    ai_on.then(call("get_accounts_agent_status", i=2000, o=100), say("never asked"))
    m = answer(ask(client, rig, start(client, rig), "Explain how monitoring is doing overall"))
    assert ai_on.calls == 1 and m["content"] == service.LIMIT_TEXT
    assert m["input_tokens"] + m["output_tokens"] <= 4000


def test_a_question_whose_input_cannot_fit_is_refused_before_anything_is_sent(client, rig, db, ai_on, monkeypatch):
    monkeypatch.setattr(settings, "CHAT_MAX_INPUT_TOKENS_PER_QUESTION", 50)
    ask(client, rig, start(client, rig), "Explain my open findings", expect=422)
    assert ai_on.calls == 0 and db.query(AgentChatMessage).count() == 0


def test_history_and_passages_are_trimmed_to_the_input_limit(monkeypatch):
    specs = tools.specs(frozenset({tools.MANAGER}))
    history = [{"role": "user", "content": "x" * 1400} for _ in range(6)]
    full = service._fit_input("What next?", [], history, specs)
    cap = token_guard.estimate_tokens(service.prompt.SYSTEM, service._compose("What next?", []), json.dumps(specs), reply=0) + 700
    monkeypatch.setattr(settings, "CHAT_MAX_INPUT_TOKENS_PER_QUESTION", cap)
    turn, kept, passages, est = service._fit_input("What next?", [], history, specs)
    assert est <= cap < full[3] and 0 < len(kept) < len(history) and kept == history[len(history) - len(kept):]


# ── per-conversation limits ──────────────────────────────────────────────────────────────────────────────────────

def test_a_conversation_at_its_token_limit_blocks_ai_but_not_local_answers(client, rig, db, ai_on):
    cid = start(client, rig)
    c = conv_of(db, cid)
    c.input_tokens, c.output_tokens = 29_000, 1_000
    db.commit()
    r = ask(client, rig, cid, "Explain my open findings", expect=409)
    assert r.headers["X-Chat-Limit"] == "conversation_tokens" and "start a new conversation" in r.json()["detail"].lower()
    assert ai_on.calls == 0
    out = ask(client, rig, cid, "What is our monitoring status?").json()
    assert "Monitoring status:" in out["assistant_message"]["content"]
    assert out["usage"]["conversation"]["limit_reached"] == "conversation_tokens"
    assert out["usage"]["conversation"]["remaining_tokens"] == 0


def test_a_question_is_not_started_when_the_conversation_cannot_hold_an_answer(client, rig, db, ai_on):
    cid = start(client, rig)
    c = conv_of(db, cid)
    c.input_tokens = 28_000                                  # 2,000 left: less than the question's own input
    db.commit()
    r = ask(client, rig, cid, "Explain my open findings", expect=409)
    assert r.headers["X-Chat-Limit"] == "conversation_tokens" and ai_on.calls == 0
    assert db.query(AgentChatMessage).filter(AgentChatMessage.conversation_id == c.id).count() == 0


def test_a_question_cannot_take_more_than_the_conversation_has_left(client, rig, db, ai_on):
    cid = start(client, rig)
    c = conv_of(db, cid)
    c.input_tokens = 26_000                                  # 4,000 left: the question's ceiling is 4,000, not 10,000
    db.commit()
    ai_on.then(say("ok", i=100, o=10))
    ask(client, rig, cid, "Explain my open findings")
    row = db.query(AgentChatMessage).filter(AgentChatMessage.role == "assistant").one()
    assert row.sources["usage"]["reserved"] == 4000


def test_a_conversation_is_limited_to_its_question_count(client, rig, db, ai_on, monkeypatch):
    monkeypatch.setattr(settings, "CHAT_MAX_QUESTIONS_PER_CONVERSATION", 3)
    cid = start(client, rig)
    for i in range(3):
        ask(client, rig, cid, "What is our monitoring status?", rid=f"req-q-{i}-0000")
    r = ask(client, rig, cid, "What is our monitoring status?", rid="req-q-3-0000", expect=409)
    assert r.headers["X-Chat-Limit"] == "conversation_questions"
    r2 = ask(client, rig, cid, "Explain my open findings", rid="req-q-4-0000", expect=409)     # AI questions too
    assert r2.headers["X-Chat-Limit"] == "conversation_questions" and ai_on.calls == 0
    again = ask(client, rig, cid, "What is our monitoring status?", rid="req-q-0-0000").json()   # a stored answer is still returned
    assert again["repeated"] is True and again["usage"]["conversation"]["remaining_questions"] == 0
    assert conv_of(db, cid).question_count == 3


def test_the_default_limits_are_the_proposed_ones():
    assert (settings.CHAT_MAX_INPUT_TOKENS_PER_QUESTION, settings.CHAT_MAX_OUTPUT_TOKENS_PER_QUESTION,
            settings.CHAT_MAX_TOKENS_PER_QUESTION) == (8000, 2000, 10000)
    assert (settings.CHAT_MAX_TOKENS_PER_CONVERSATION, settings.CHAT_MAX_QUESTIONS_PER_CONVERSATION) == (30000, 20)
    assert token_guard.DEFAULT_BUDGET == 300_000


# ── the monthly allowance: warnings, exhaustion, reservations, trial, isolation ──────────────────────────────────

def jobs(db, rig):
    return sorted(j.dedupe for j in db.query(AgentNotificationJob)
                  .filter(AgentNotificationJob.society_id == rig.sid, AgentNotificationJob.dedupe.like("ai-budget:%")))


def test_each_warning_level_is_queued_once_and_the_last_blocks_the_provider(client, rig, db, ai_on):
    budget(db, rig, 100_000)
    month = token_guard.month_of(db, rig.sid)
    ai_on.then(say("a", i=70_000, o=5_000))
    first = ask(client, rig, start(client, rig), "Explain my open findings").json()          # 75,000 of 100,000
    assert jobs(db, rig) == [f"ai-budget:{month}:75"] and first["usage"]["monthly"]["warning"] == 75
    ai_on.then(say("b", i=1_500, o=100))                                                      # 76,600: still the 75% level
    ask(client, rig, start(client, rig), "Explain my open findings")
    assert jobs(db, rig) == [f"ai-budget:{month}:75"]
    ai_on.then(say("c", i=14_000, o=500))                                                     # 91,100
    ask(client, rig, start(client, rig), "Explain my open findings")
    assert jobs(db, rig) == [f"ai-budget:{month}:75", f"ai-budget:{month}:90"]
    ai_on.then(say("d", i=3_500, o=500))                                                      # 95,100: still the 90% level
    ai_on.then(say("e", i=5_000, o=500))                                                      # 100,600: the 100% level
    ask(client, rig, start(client, rig), "Explain my open findings")
    assert jobs(db, rig) == [f"ai-budget:{month}:75", f"ai-budget:{month}:90"]
    ask(client, rig, start(client, rig), "Explain my open findings")
    assert jobs(db, rig) == [f"ai-budget:{month}:100", f"ai-budget:{month}:75", f"ai-budget:{month}:90"]
    stop = ask(client, rig, start(client, rig), "Explain my open findings").json()
    assert stop["ai_available"] is False and stop["code"] == "over_budget" and ai_on.calls == 5
    assert "keeps working" in stop["reason"] or "allowance" in stop["reason"]
    assert answer(ask(client, rig, start(client, rig), "What is our monitoring status?"))["answered_by"] == "local"
    assert jobs(db, rig).count(f"ai-budget:{month}:100") == 1


def test_the_warning_texts_say_what_still_works(db, rig):
    notify.notify_ai_budget(db, rig.sid, 100, "2026-12", 300_000, 300_000, commit=False)
    notify.notify_ai_budget(db, rig.sid, 100, "2026-12", 310_000, 300_000, commit=False)             # the same level again
    db.commit()
    (job,) = db.query(AgentNotificationJob).filter(AgentNotificationJob.dedupe == "ai-budget:2026-12:100").all()
    assert "used up" in job.title and "keep working" in job.body


def test_a_reservation_held_by_a_question_in_progress_counts_against_the_allowance(client, rig, db, ai_on):
    cid = start(client, rig)
    other = start(client, rig)
    db.add(AgentChatMessage(conversation_id=UUID(other), society_id=rig.sid, user_id=rig.admin["user"].id, role="user",
                            content="in flight", status="pending", request_id="req-held-0001", reserved_tokens=299_000,
                            reserved_until=datetime.utcnow() + timedelta(minutes=5)))
    db.commit()
    assert token_guard.reserved_tokens(db, rig.sid) == 299_000
    out = ask(client, rig, cid, "Explain my open findings").json()
    assert out["ai_available"] is False and out["code"] == "over_budget" and ai_on.calls == 0
    held = db.query(AgentChatMessage).filter(AgentChatMessage.request_id == "req-held-0001").one()
    held.reserved_until = datetime.utcnow() - timedelta(seconds=1)                                  # it never finished: expired
    db.commit()
    assert token_guard.reserved_tokens(db, rig.sid) == 0
    ai_on.then(say("ok", i=100, o=10))
    assert ask(client, rig, cid, "Explain my open findings").json()["ai_available"] is True


def test_the_reservation_is_replaced_by_the_actual_usage(client, rig, db, ai_on):
    ai_on.then(say("ok", i=400, o=40))
    ask(client, rig, start(client, rig), "Explain my open findings")
    assert token_guard.reserved_tokens(db, rig.sid) == 0 and token_guard.spent_this_month(db, rig.sid) == 440
    assert all(m.reserved_tokens is None for m in db.query(AgentChatMessage).all())


def test_a_reservation_in_one_society_does_not_touch_another(client, two, db, ai_on):
    a, b = two
    cb = start(client, b)
    db.add(AgentChatMessage(conversation_id=UUID(cb), society_id=b.sid, user_id=b.admin["user"].id, role="user", content="x",
                            status="pending", request_id="req-held-0002", reserved_tokens=299_000,
                            reserved_until=datetime.utcnow() + timedelta(minutes=5)))
    db.commit()
    assert token_guard.reserved_tokens(db, a.sid) == 0 and token_guard.reserved_tokens(db, b.sid) == 299_000
    ai_on.then(say("ok", i=100, o=10))
    assert ask(client, a, start(client, a), "Explain my open findings").json()["ai_available"] is True
    assert ask(client, b, start(client, b), "Explain my open findings").json()["code"] == "over_budget"


def test_the_effective_allowance_is_the_lower_of_the_plan_and_the_committee_budget(db, rig):
    s = get_settings(db, rig.sid)
    s.ai_monthly_token_budget = 10_000_000
    left, code, _ = token_guard.remaining(db, rig.sid, s)
    assert (left, code) == (300_000, None)                                  # the growth plan's allowance is the lower
    s.ai_monthly_token_budget = 120_000
    assert token_guard.remaining(db, rig.sid, s)[0] == 120_000              # the committee's own is the lower
    row = token_guard._row(db, rig.sid, "chat")
    row.input_tokens = 100_000
    db.flush()
    assert token_guard.remaining(db, rig.sid, s)[0] == 20_000
    s.ai_monthly_token_budget = 0
    assert token_guard.remaining(db, rig.sid, s)[:2] == (0, "over_budget")


def test_the_trial_allowance_and_the_subscription_still_apply(client, db, ai_on):
    trial = make_rig(db, "tcT")
    trial.society.account_status = AccountStatus.TRIAL
    trial.society.trial_start_date = date.today() - timedelta(days=3)
    trial.society.trial_end_date = date.today() + timedelta(days=20)
    db.commit()
    ai_on.then(say("ok", i=100, o=10))
    assert ask(client, trial, start(client, trial), "Explain my open findings").json()["usage"]["monthly"]["budget"] == 50_000
    row = token_guard._row(db, trial.sid, "chat")
    row.input_tokens = 49_900
    db.commit()
    assert ask(client, trial, start(client, trial), "Explain my open findings").json()["code"] == "over_budget"
    starter = make_rig(db, "tcP", plan="starter")
    assert ask(client, starter, start(client, starter), "Explain my open findings").json()["code"] == "not_included"
    assert ai_on.calls == 1


def test_the_status_endpoint_shows_the_monthly_usage(client, rig, db, ai_on):
    ai_on.then(say("ok", i=1_000, o=200))
    ask(client, rig, start(client, rig), "Explain my open findings")
    u = client.get(f"{API}/status", headers=rig.manager["headers"]).json()["usage"]
    assert u["monthly"]["budget"] == 300_000 and u["monthly"]["spent"] == 1_200 and u["monthly"]["remaining"] == 298_800
    assert u["conversation"] is None


def test_conversations_report_their_usage_and_stay_private(client, two, db, ai_on):
    a, b = two
    ai_on.then(say("ok", i=100, o=10))
    cid = start(client, a)
    ask(client, a, cid, "Explain my open findings")
    ask(client, a, cid, "What is our monitoring status?")
    got = client.get(f"{API}/conversations/{cid}", headers=a.manager["headers"]).json()["conversation"]["usage"]
    assert (got["tokens"], got["questions"], got["local_answers"], got["ai_answers"]) == (110, 2, 1, 1)
    assert client.get(f"{API}/conversations/{cid}", headers=b.manager["headers"]).status_code == 404


def test_nothing_the_assistant_can_reach_writes(client, rig, db, ai_on):
    f = finding(db, rig)
    before = (f.status, db.query(AgentNotificationJob).count())
    for q in ("What is our monitoring status?", "Show pending proposals.", f"What happened to finding ID {f.id}?"):
        ask(client, rig, start(client, rig), q)
    db.refresh(f)
    assert (f.status, db.query(AgentNotificationJob).count()) == before
