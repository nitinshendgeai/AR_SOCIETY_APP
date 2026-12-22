"""Final verification of the local-first assistant and the token controls across EVERY AI feature.

* A. natural wording of plain factual questions is answered from the agent's own records (no provider), while anything that
  asks for an explanation, a comparison, an opinion or a narrowed search still goes to the provider.
* B. the provider client's retries: usage the provider reported is counted once; attempts with no report are counted apart
  (never assumed to be free); a reservation is never left behind.
* C. the assistant, Draft an Entry, bye-law answers and contract review share ONE allowance: a request in flight holds its
  share (visible to the others), is replaced by the provider's reported usage, and is released when the request fails.
* E. Draft an Entry with the token controls: local reading costs nothing and works with AI off or the allowance used up;
  AI-assisted reading holds and records tokens; nothing is posted before a different person approves.
No provider is ever contacted."""
import time
from datetime import datetime, timedelta
from uuid import UUID

import pytest

from app.core.config import settings
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent.assist import bylaws, claude, entries, token_guard
from app.modules.accounts_agent.chat import limits, local, openai_client
from app.modules.accounts_agent.chat.openai_client import ProviderError
from app.modules.accounts_agent.models.agent import AgentAiReservation, AgentAiUsage, AgentFinding
from app.modules.accounts_agent.models.chat import AgentChatConversation, AgentChatMessage
from app.modules.accounts_agent.services.engine import get_settings
from tests.accounts_agent.chat_helpers import (  # noqa: F401
    KEY, FakeSdk, ai_on, ask, call, finding, make_rig, proposal, say, sdk_error, sdk_response, start,
)


@pytest.fixture
def rig(db):
    return make_rig(db, "sb")


def answer(r):
    return r.json()["assistant_message"]


def usage_rows(db, rig):
    db.expire_all()
    return {r.feature: r for r in db.query(AgentAiUsage).filter(AgentAiUsage.society_id == rig.sid).all()}


def total_tokens(db, rig):
    return sum(r.input_tokens + r.output_tokens for r in usage_rows(db, rig).values())


# ═════ A. natural wording ═══════════════════════════════════════════════════════════════════════════════════════════

LOCAL = [
    ("How is monitoring?", "Monitoring status:"),
    ("Is the worker running?", "Monitoring status:"),
    ("What's the monitoring status", "Monitoring status:"),
    ("Any open findings?", "finding(s) match"),
    ("How many findings are open?", "Open findings:"),
    ("Show pending approvals.", "proposal(s) match"),
    ("How many proposals are waiting?", "Proposals:"),
    ("How many approvals are pending?", "Proposals:"),
    ("Do we have any failed notifications?", "Failed or parked alerts:"),
    ("Any failed alerts?", "Failed or parked alerts:"),
    ("Is automatic correction enabled?", "Automatic correction is effectively"),
    ("Is auto correction on?", "Automatic correction is effectively"),
    ("How many AI tokens are left?", "AI allowance this period"),
]


@pytest.mark.parametrize("text,expect", LOCAL)
def test_natural_factual_questions_are_answered_locally(client, rig, db, ai_on, text, expect):
    finding(db, rig), proposal(db, rig, finding(db, rig))
    m = answer(ask(client, rig, start(client, rig, "admin"), text, who="admin"))     # alert delivery details are for admins
    assert ai_on.calls == 0, text
    assert expect in m["content"] and m["answered_by"] == "local" and m["total_tokens"] == 0
    assert total_tokens(db, rig) == 0


def test_any_open_findings_lists_only_open_findings(client, rig, db, ai_on):
    open_ = finding(db, rig, title="Still open")
    done = finding(db, rig, title="Already resolved")
    done.status = "RESOLVED"
    db.commit()
    m = answer(ask(client, rig, start(client, rig), "Any open findings?"))
    assert ai_on.calls == 0 and "Still open" in m["content"] and "Already resolved" not in m["content"]


@pytest.mark.parametrize("text", [
    "Why is monitoring off?",                                   # asks for a reason
    "How is monitoring different from the compliance scan?",     # a comparison
    "Should I approve the pending approvals?",                   # an opinion
    "Compare pending proposals with findings",
    "What does the bye-law say about approvals?",
    "Show findings and explain them",
    "how do I approve pending proposals",
    "Is monitoring needed?",                                    # not a status question
    "How is the monitoring of vendor payments done?",
    "Any issues with the bank?",                                 # a topic the router cannot filter on
    "Any findings about vendor payments?",                       # narrowed: the provider can search
    "How many proposals did we get last month?",                 # narrowed by time
    "Show findings for flat A-101",
])
def test_explanations_comparisons_and_narrowed_questions_still_go_to_the_provider(client, rig, db, ai_on, text):
    ai_on.then(say("An answer.", i=200, o=30))
    answer(ask(client, rig, start(client, rig), text))
    assert ai_on.calls == 1, text


@pytest.mark.parametrize("text", ["Findings?", "What about proposals?", "Tell me more", "approvals", "ok"])
def test_ambiguous_wording_is_not_guessed_at_locally(client, rig, db, ai_on, text):
    ai_on.then(say("Which one do you mean?", i=100, o=10))
    answer(ask(client, rig, start(client, rig), text))
    assert ai_on.calls == 1, text


def test_the_classifier_is_plain_text_rules_and_asks_no_model(monkeypatch):
    monkeypatch.setattr(openai_client, "respond", lambda **k: pytest.fail("a model must not classify"))
    monkeypatch.setattr(claude, "_client", lambda: pytest.fail("a model must not classify"))
    assert [f.__name__ for f in local.classify("How is monitoring?")] == ["_status"]
    assert local.classify("How is monitoring?") == local.classify("how is monitoring?")      # deterministic
    assert local.classify("x" * 301) == []                                                   # long questions are not guessed at


# ═════ B. provider retries and usage ════════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def sdk(monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNTS_AGENT_AI_ENABLED", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", KEY)
    monkeypatch.setattr(settings, "OPENAI_MAX_RETRIES", 2)
    monkeypatch.setattr(openai_client, "_sleep", lambda s: None)

    def install(*items):
        fake = FakeSdk(*items)
        monkeypatch.setattr(openai_client, "_client", lambda: fake)
        return fake
    return install


def go():
    return openai_client.respond(instructions="s", input_items=[{"role": "user", "content": "q"}], user_key="u",
                                 deadline=time.monotonic() + 30)


def test_a_retried_step_counts_the_usage_of_the_response_that_arrived_once(sdk):
    sdk(sdk_error("500"), sdk_error("timeout"), sdk_response("ok", i=300, o=40))
    t = go()
    assert (t.input_tokens, t.output_tokens) == (300, 40) and t.unknown_attempts == 2


def test_a_step_that_fails_every_attempt_reports_unknown_attempts_not_zero_cost(sdk):
    sdk(sdk_error("500"), sdk_error("500"), sdk_error("500"))
    with pytest.raises(ProviderError) as e:
        go()
    assert (e.value.input_tokens, e.value.output_tokens, e.value.unknown_attempts) == (0, 0, 3)


def test_a_non_transient_failure_is_one_unknown_attempt(sdk):
    sdk(sdk_error("auth"))
    with pytest.raises(ProviderError) as e:
        go()
    assert e.value.unknown_attempts == 1


def test_a_failed_response_that_reports_usage_keeps_it(sdk):
    from types import SimpleNamespace as NS
    sdk(NS(model="m", status="failed", output=[], output_text="", incomplete_details=None,
           usage=NS(input_tokens=500, output_tokens=25)))
    with pytest.raises(ProviderError) as e:
        go()
    assert (e.value.input_tokens, e.value.output_tokens, e.value.unknown_attempts) == (500, 25, 0)


def test_a_failed_response_without_usage_is_unknown(sdk):
    from types import SimpleNamespace as NS
    sdk(NS(model="m", status="failed", output=[], output_text="", incomplete_details=None, usage=None))
    with pytest.raises(ProviderError) as e:
        go()
    assert (e.value.input_tokens, e.value.output_tokens, e.value.unknown_attempts) == (0, 0, 1)


def test_a_response_that_cannot_be_read_but_was_charged_keeps_its_usage(sdk, monkeypatch):
    from types import SimpleNamespace as NS
    bad = NS(model="m", status="completed", output=None, output_text="", incomplete_details=None,
             usage=NS(input_tokens=210, output_tokens=7))
    sdk(bad)
    monkeypatch.setattr(openai_client, "_parse", lambda resp: (_ for _ in ()).throw(ValueError("unreadable")))
    with pytest.raises(ProviderError) as e:
        go()
    assert (e.value.input_tokens, e.value.output_tokens) == (210, 7)


def test_usage_reported_with_a_failure_is_recorded_once_in_both_places(client, rig, db, ai_on):
    boom = ProviderError("provider_error")
    boom.input_tokens, boom.output_tokens, boom.unknown_attempts = 300, 50, 2
    ai_on.then(call("get_accounts_agent_status", i=100, o=20), boom)
    cid = start(client, rig)
    ask(client, rig, cid, "Explain how monitoring is doing", rid="req-usage-0001", expect=503)
    db.expire_all()
    c = db.get(AgentChatConversation, UUID(cid))
    row = usage_rows(db, rig)["chat"]
    assert (c.input_tokens, c.output_tokens) == (400, 70)                      # the round before + the failed one, once
    assert (row.input_tokens, row.output_tokens, row.ai_calls, row.failed_calls) == (400, 70, 1, 1)
    assert row.unknown_usage_calls == 2                                         # counted apart, not as free requests
    assert all(m.reserved_tokens is None for m in db.query(AgentChatMessage).all())
    assert token_guard.reserved_tokens(db, rig.sid) == 0


def test_a_failure_with_no_usage_at_all_is_counted_as_unknown_and_charges_nothing(client, rig, db, ai_on):
    ai_on.then(ProviderError("unavailable"))
    cid = start(client, rig)
    ask(client, rig, cid, "Explain how monitoring is doing", rid="req-usage-0002", expect=503)
    row = usage_rows(db, rig)["chat"]
    assert (row.input_tokens, row.output_tokens, row.failed_calls, row.unknown_usage_calls) == (0, 0, 1, 1)
    assert token_guard.reserved_tokens(db, rig.sid) == 0


def test_a_turn_without_a_usage_report_is_unknown_not_free(client, rig, db, ai_on):
    ai_on.then(say("Fine.", i=0, o=0))
    ask(client, rig, start(client, rig), "Explain how monitoring is doing")
    assert usage_rows(db, rig)["chat"].unknown_usage_calls == 1


# ═════ C. one allowance for every feature ═══════════════════════════════════════════════════════════════════════════

def hold(db, rig, feature, tokens, seconds=300):
    """Another feature's request in flight, as reserve_call leaves it."""
    r = AgentAiReservation(society_id=rig.sid, feature=feature, tokens=tokens, status="held",
                           expires_at=datetime.utcnow() + timedelta(seconds=seconds))
    db.add(r)
    db.commit()
    return r.id


def test_another_features_hold_counts_against_the_assistant(client, rig, db, ai_on):
    hold(db, rig, "entry_reading", 299_000)
    assert token_guard.reserved_tokens(db, rig.sid) == 299_000
    out = ask(client, rig, start(client, rig), "Explain my open findings").json()
    assert out["ai_available"] is False and out["code"] == "over_budget" and ai_on.calls == 0


def test_a_lapsed_hold_frees_the_allowance(client, rig, db, ai_on):
    hold(db, rig, "contract_review", 299_000, seconds=-1)
    assert token_guard.reserved_tokens(db, rig.sid) == 0
    ai_on.then(say("ok", i=100, o=10))
    assert ask(client, rig, start(client, rig), "Explain my open findings").json()["ai_available"] is True


def test_an_assistant_question_in_flight_blocks_a_bye_law_answer(client, rig, db, ai_on):
    cid = start(client, rig)
    db.add(AgentChatMessage(conversation_id=UUID(cid), society_id=rig.sid, user_id=rig.admin["user"].id, role="user",
                            content="in flight", status="pending", request_id="req-flight-001", reserved_tokens=299_500,
                            reserved_until=datetime.utcnow() + timedelta(minutes=5)))
    db.commit()
    held, code, msg = token_guard.reserve_call(db, rig.sid, get_settings(db, rig.sid), "bylaw_answer", 2_000)
    assert held is None and code == "over_budget" and "allowance" in msg
    assert db.query(AgentAiReservation).filter(AgentAiReservation.society_id == rig.sid).count() == 0


def test_a_hold_is_visible_while_the_request_is_sent_and_replaced_by_the_actual_usage(rig, db):
    s = get_settings(db, rig.sid)
    seen = {}

    def send():
        seen["held"] = token_guard.reserved_tokens(db, rig.sid)
        seen["refused"] = token_guard.reserve_call(db, rig.sid, s, "entry_reading", 299_000)[0]     # a second feature, meanwhile
        return "answer"

    sent, result, code, msg = token_guard.reserved_call(db, rig.sid, s, "bylaw_answer", 1_000, send,
                                                       lambda: {"input_tokens": 700, "output_tokens": 90}, hold=2_500)
    assert (sent, result, seen["held"], seen["refused"]) == (True, "answer", 2_500, None)
    rows = usage_rows(db, rig)
    assert (rows["bylaw_answer"].input_tokens, rows["bylaw_answer"].output_tokens, rows["bylaw_answer"].ai_calls) == (700, 90, 1)
    assert token_guard.reserved_tokens(db, rig.sid) == 0
    assert token_guard.spent_this_month(db, rig.sid) == 790


def test_a_request_that_raises_or_fails_releases_its_hold_and_counts_what_was_reported(rig, db):
    s = get_settings(db, rig.sid)

    def boom():
        raise RuntimeError("network")
    with pytest.raises(RuntimeError):
        token_guard.reserved_call(db, rig.sid, s, "contract_review", 1_000, boom, lambda: None, hold=4_000)
    row = usage_rows(db, rig)["contract_review"]
    assert (row.ai_calls, row.failed_calls, row.unknown_usage_calls, row.input_tokens) == (1, 1, 1, 0)
    sent, result, *_ = token_guard.reserved_call(db, rig.sid, s, "contract_review", 1_000, lambda: None,
                                                 lambda: {"input_tokens": 400, "output_tokens": 0}, hold=4_000)
    assert sent and result is None
    row = usage_rows(db, rig)["contract_review"]
    assert (row.failed_calls, row.input_tokens, row.unknown_usage_calls) == (2, 400, 1)
    assert token_guard.reserved_tokens(db, rig.sid) == 0


def test_a_refused_request_is_not_held_or_charged(rig, db):
    s = get_settings(db, rig.sid)
    s.ai_monthly_token_budget = 500
    db.commit()
    sent, result, code, msg = token_guard.reserved_call(db, rig.sid, s, "bylaw_answer", 1_000,
                                                       lambda: pytest.fail("must not be sent"), lambda: None)
    assert (sent, result, code) == (False, None, "over_budget")
    assert token_guard.reserved_tokens(db, rig.sid) == 0 and total_tokens(db, rig) == 0


def test_a_stale_hold_is_replaced_not_stacked(rig, db):
    old = hold(db, rig, "bylaw_answer", 200_000, seconds=-5)       # a request that never came back
    s = get_settings(db, rig.sid)
    held, *_ = token_guard.reserve_call(db, rig.sid, s, "bylaw_answer", 1_000, hold=3_000)
    assert held.tokens == 3_000 and token_guard.reserved_tokens(db, rig.sid) == 3_000
    assert db.get(AgentAiReservation, old).status == "expired"


def test_bye_law_answers_go_through_the_shared_reservation(rig, db, monkeypatch):
    from tests.accounts_agent.test_assist import _model
    _model(rig)
    monkeypatch.setattr(claude, "configured", lambda: True)
    s = get_settings(db, rig.sid)
    s.llm_provider = "anthropic"
    db.commit()
    seen = {}

    def fake(question, clauses, facts):
        seen["held"] = token_guard.reserved_tokens(db, rig.sid)
        claude._last.usage = {"input_tokens": 800, "output_tokens": 120}
        return claude.BylawAnswer(answer="Fourteen clear days [C1].", cited=["C1"], answered_by_sources=True,
                                  needs_professional_review=False)
    monkeypatch.setattr(claude, "answer_bylaw_question", fake)
    out = bylaws.ask(db, rig.sid, "How many days notice for a general meeting?", rig.admin["user"], s)
    assert out["ai_generated"] is True and seen["held"] > 0
    row = usage_rows(db, rig)["bylaw_answer"]
    assert (row.input_tokens, row.output_tokens) == (800, 120)


def test_contract_review_goes_through_the_shared_reservation(rig, db, monkeypatch):
    from app.modules.accounts_agent.routes import contracts
    monkeypatch.setattr(claude, "configured", lambda: True)
    s = get_settings(db, rig.sid)
    s.llm_provider = "anthropic"
    db.commit()
    seen = {}

    def fake(text, known):
        seen["held"] = token_guard.reserved_tokens(db, rig.sid)
        claude._last.usage = {"input_tokens": 1500, "output_tokens": 300}
        return claude.ContractReading(points=[])
    monkeypatch.setattr(claude, "review_contract", fake)
    used, note = contracts._ai_pass(db, rig.sid, s, {"pages": [{"text": "This agreement is made between the parties."}], "findings": []})
    assert seen["held"] >= claude.CONTRACT_MAX_TOKENS // 2
    row = usage_rows(db, rig)["contract_review"]
    assert (row.input_tokens, row.output_tokens) == (1500, 300)


def test_cross_feature_requests_cannot_overspend_a_shared_remainder(rig, db):
    """Two features each want most of what is left: the first holds it, the second is refused; after the first settles with
    its (smaller) actual usage the second fits."""
    s = get_settings(db, rig.sid)
    s.ai_monthly_token_budget = 10_000
    db.commit()
    first, *_ = token_guard.reserve_call(db, rig.sid, s, "entry_reading", 6_000, hold=7_000)
    second, code, _ = token_guard.reserve_call(db, rig.sid, s, "bylaw_answer", 6_000, hold=7_000)
    assert first.tokens == 7_000 and second is None and code == "over_budget"
    token_guard.settle_call(db, rig.sid, "entry_reading", first, {"input_tokens": 900, "output_tokens": 100}, ok=True)
    again, *_ = token_guard.reserve_call(db, rig.sid, s, "bylaw_answer", 6_000, hold=7_000)
    assert again.tokens == 7_000 and token_guard.spent_this_month(db, rig.sid) == 1_000


# ═════ D. strict limits, all rounds ═════════════════════════════════════════════════════════════════════════════════

def test_no_round_is_sent_when_the_remaining_limits_cannot_hold_it(client, rig, db, ai_on):
    ai_on.then(call("get_accounts_agent_status", i=100, o=1_950), say("never sent", i=1, o=1))
    m = answer(ask(client, rig, start(client, rig), "Explain how monitoring is doing"))
    assert ai_on.calls == 1 and "size limit" in m["content"].lower()
    row = usage_rows(db, rig)["chat"]
    assert (row.input_tokens, row.output_tokens) == (100, 1_950)


def test_every_request_is_capped_by_what_is_left_of_each_limit(client, rig, db, ai_on):
    ai_on.then(call("get_accounts_agent_status", i=1_500, o=900), call("get_monitoring_summary", i=1_500, o=900),
               say("Done.", i=1_500, o=100))
    answer(ask(client, rig, start(client, rig), "Explain how monitoring is doing"))
    caps = [r["max_output_tokens"] for r in ai_on.requests]
    assert len(caps) == 3 and caps[0] <= 1_200 and caps[1] <= 1_100 and caps[2] <= 200     # 2,000 in all, and 10,000 in all
    assert all(c >= 100 for c in caps)


# ═════ E. Draft an Entry ════════════════════════════════════════════════════════════════════════════════════════════

@pytest.fixture
def ent(db, monkeypatch):
    from tests.accounts_agent.legal_helpers import LRig
    r = LRig(db, "ent")
    from app.models.society import AccountStatus
    r.society.account_status, r.society.is_trial, r.society.subscription_plan = AccountStatus.ACTIVE, False, "growth"
    db.commit()
    r.parse_calls = []
    return r


def ai_for_entries(monkeypatch, db, rig, enabled=True, budget=None, usage=(900, 150), result="parsed"):
    monkeypatch.setattr(claude, "configured", lambda: True)
    s = get_settings(db, rig.sid)
    s.llm_provider = "anthropic" if enabled else "disabled"
    if budget is not None:
        s.ai_monthly_token_budget = budget
    db.commit()
    seen = rig.parse_calls

    def fake(text, ledgers, vendors, today):
        seen.append({"held": token_guard.reserved_tokens(db, rig.sid)})
        claude._last.submitted = True                  # the request reached the provider
        claude._last.usage = {"input_tokens": usage[0], "output_tokens": usage[1]} if usage else None
        if result is None:
            return None
        return claude.EntryParse(voucher_type="payment", amount="4500", ledger_id=str(rig.chart["lift_maintenance"].id),
                                 money_account="cash", narration="Lift AMC", unclear=[])
    monkeypatch.setattr(claude, "parse_entry_request", fake)
    return get_settings(db, rig.sid)


def lift(rig):
    return str(rig.chart["lift_maintenance"].id)


def test_local_transaction_reading_consumes_no_tokens(ent, db, monkeypatch):
    s = ai_for_entries(monkeypatch, db, ent)
    out = entries.draft(db, ent.sid, ent.admin["user"], {"text": "lift AMC paid 4500 cash", "amount": "4500", "ledger_id": lift(ent)},
                        s, save=False)
    assert out["amount"] == "4500.00" and ent.parse_calls == []
    row = usage_rows(db, ent)["entry_reading"]
    assert (row.answered_locally, row.ai_calls, row.input_tokens, row.output_tokens) == (1, 0, 0, 0)
    assert total_tokens(db, ent) == 0


def test_ai_assisted_reading_holds_and_then_records_the_actual_tokens(ent, db, monkeypatch):
    s = ai_for_entries(monkeypatch, db, ent)
    out = entries.draft(db, ent.sid, ent.admin["user"], {"text": "settled the yearly one, 4500 cash"}, s, save=False)
    assert out["amount"] == "4500.00" and out["lines"][0]["account"] == ent.chart["lift_maintenance"].name
    assert len(ent.parse_calls) == 1 and ent.parse_calls[0]["held"] >= claude.ENTRY_MAX_TOKENS // 2     # held while it was sent
    row = usage_rows(db, ent)["entry_reading"]
    assert (row.ai_calls, row.input_tokens, row.output_tokens, row.failed_calls) == (1, 900, 150, 0)
    assert token_guard.reserved_tokens(db, ent.sid) == 0


def test_with_ai_switched_off_the_description_is_still_read_locally(ent, db, monkeypatch):
    s = ai_for_entries(monkeypatch, db, ent, enabled=False)
    out = entries.draft(db, ent.sid, ent.admin["user"], {"text": "paid 4500 cash", "voucher_type": "payment"}, s, save=False)
    assert ent.parse_calls == [] and (out.get("amount") == "4500.00" or out.get("questions"))
    assert "entry_reading" not in usage_rows(db, ent) or total_tokens(db, ent) == 0


def test_an_exhausted_allowance_does_not_stop_local_reading(ent, db, monkeypatch):
    s = ai_for_entries(monkeypatch, db, ent, budget=0)
    local_out = entries.draft(db, ent.sid, ent.admin["user"],
                              {"text": "lift AMC paid 4500 cash", "amount": "4500", "ledger_id": lift(ent)}, s, save=False)
    assert local_out["amount"] == "4500.00" and local_out["lines"]
    needs_ai = entries.draft(db, ent.sid, ent.admin["user"], {"text": "settled the yearly one, 4500 cash"}, s, save=False)
    assert ent.parse_calls == []                                                 # the provider was never asked
    assert needs_ai.get("questions") or needs_ai.get("lines") is not None        # the app answers (or asks), it does not fail
    row = usage_rows(db, ent)["entry_reading"]
    assert row.over_budget == 1 and row.answered_locally == 1 and total_tokens(db, ent) == 0


def test_a_failed_provider_call_reconciles_its_reservation(ent, db, monkeypatch):
    s = ai_for_entries(monkeypatch, db, ent, usage=(600, 0), result=None)
    entries.draft(db, ent.sid, ent.admin["user"], {"text": "settled the yearly one, 4500 cash"}, s, save=False)
    row = usage_rows(db, ent)["entry_reading"]
    assert (row.ai_calls, row.failed_calls, row.input_tokens) == (1, 1, 600)
    assert token_guard.reserved_tokens(db, ent.sid) == 0


def test_a_failed_call_with_no_usage_report_is_unknown_not_free(ent, db, monkeypatch):
    s = ai_for_entries(monkeypatch, db, ent, usage=None, result=None)
    entries.draft(db, ent.sid, ent.admin["user"], {"text": "settled the yearly one, 4500 cash"}, s, save=False)
    row = usage_rows(db, ent)["entry_reading"]
    assert (row.ai_calls, row.failed_calls, row.unknown_usage_calls) == (1, 1, 1)


def test_drafting_with_ai_posts_nothing_before_a_different_person_approves(ent, db, monkeypatch):
    s = ai_for_entries(monkeypatch, db, ent)
    before = db.query(Voucher).filter(Voucher.society_id == ent.sid).count()
    entries.draft(db, ent.sid, ent.admin["user"], {"text": "settled the yearly one, 4500 cash"}, s, save=False)
    assert db.query(Voucher).filter(Voucher.society_id == ent.sid).count() == before           # a preview saves nothing
    out = entries.draft(db, ent.sid, ent.admin["user"], {"text": "settled the yearly one, 4500 cash"}, s, save=True)
    v = db.get(Voucher, UUID(out["voucher_id"]))
    assert out["saved"] is True and v.approval_status == "pending"
    from app.modules.accounts.services.accounts_service import AccountsService
    with pytest.raises(Exception):                                                # maker-checker is unchanged
        AccountsService(db).approve_manual_voucher(v.id, ent.admin["user"])
    db.rollback()
    AccountsService(db).approve_manual_voucher(v.id, ent.chair["user"])
    assert db.get(Voucher, v.id).approval_status == "approved"



# ═════ Reservation ownership, expiry and settlement ═════════════════════════════════════════════════════════════════

def reserve(db, rig, feature="bylaw_answer", est=1_000, hold=2_000):
    held, code, msg = token_guard.reserve_call(db, rig.sid, get_settings(db, rig.sid), feature, est, hold)
    assert held is not None, (code, msg)
    return held


def status_of(db, held):
    db.expire_all()
    return db.get(AgentAiReservation, held.id).status


def expire(db, held):
    db.expire_all()
    db.get(AgentAiReservation, held.id).expires_at = datetime.utcnow() - timedelta(seconds=1)
    db.commit()


USE = {"input_tokens": 700, "output_tokens": 90}


def test_every_reservation_has_its_own_id_and_status(rig, db):
    a, b = reserve(db, rig), reserve(db, rig, "entry_reading")
    assert a.id != b.id and status_of(db, a) == status_of(db, b) == "held"


def test_a_duplicate_settlement_records_the_usage_once(rig, db):
    a = reserve(db, rig)
    assert token_guard.settle_call(db, rig.sid, "bylaw_answer", a, USE, ok=True) is True
    assert token_guard.settle_call(db, rig.sid, "bylaw_answer", a, USE, ok=True) is False
    row = usage_rows(db, rig)["bylaw_answer"]
    assert (row.ai_calls, row.input_tokens, row.output_tokens) == (1, 700, 90) and status_of(db, a) == "settled"


def test_a_released_or_settled_reservation_cannot_be_closed_again(rig, db):
    a, b = reserve(db, rig), reserve(db, rig)
    assert token_guard.release_call(db, rig.sid, "bylaw_answer", a) is True
    assert token_guard.release_call(db, rig.sid, "bylaw_answer", a) is False                  # double release
    assert token_guard.settle_call(db, rig.sid, "bylaw_answer", a, USE, ok=True) is False      # settle after release
    token_guard.settle_call(db, rig.sid, "bylaw_answer", b, USE, ok=True)
    assert token_guard.release_call(db, rig.sid, "bylaw_answer", b) is False                   # release after settle
    row = usage_rows(db, rig)["bylaw_answer"]
    assert (row.ai_calls, row.unsent_calls, row.input_tokens) == (1, 1, 700)


def test_settling_one_reservation_leaves_every_other_untouched(rig, db):
    a, b, c = reserve(db, rig), reserve(db, rig, "entry_reading"), reserve(db, rig, "contract_review")
    token_guard.settle_call(db, rig.sid, "entry_reading", b, USE, ok=True)
    assert (status_of(db, a), status_of(db, b), status_of(db, c)) == ("held", "settled", "held")
    assert token_guard.reserved_tokens(db, rig.sid) == a.tokens + c.tokens


def test_a_late_settlement_never_changes_the_reservation_that_took_its_place(rig, db):
    s = get_settings(db, rig.sid)
    s.ai_monthly_token_budget = 3_000                                  # room for one hold of 2,000 at a time
    db.commit()
    a = reserve(db, rig)
    assert token_guard.reserve_call(db, rig.sid, s, "entry_reading", 1_500, 2_000)[0] is None     # no room while A holds it
    expire(db, a)                                                      # A is still running, but its time is up
    b = reserve(db, rig, "entry_reading", est=1_500)              # B takes the released allowance
    assert status_of(db, a) == "expired" and status_of(db, b) == "held"
    assert token_guard.settle_call(db, rig.sid, "bylaw_answer", a, {"input_tokens": 1_500, "output_tokens": 300}, ok=True)
    assert status_of(db, a) == "settled" and status_of(db, b) == "held"                        # B is intact
    db.expire_all()
    assert db.get(AgentAiReservation, b.id).tokens == 2_000
    assert token_guard.reserved_tokens(db, rig.sid) == 2_000                                   # only B's
    assert token_guard.spent_this_month(db, rig.sid) == 1_800                                  # A's actual usage, reconciled
    left, code, _ = token_guard.remaining(db, rig.sid, s)
    assert left == 0 and code == "over_budget"                                                 # never negative
    assert token_guard.summary(db, rig.sid, s)["left_tokens"] >= 0
    assert token_guard.settle_call(db, rig.sid, "entry_reading", b, USE, ok=True)               # B settles normally later
    assert token_guard.reserved_tokens(db, rig.sid) == 0


def test_an_expired_reservation_frees_its_tokens_even_before_it_is_marked(rig, db):
    a = reserve(db, rig, est=1_000, hold=299_000)
    assert token_guard.reserve_call(db, rig.sid, get_settings(db, rig.sid), "entry_reading", 5_000)[0] is None
    expire(db, a)
    assert token_guard.reserved_tokens(db, rig.sid) == 0 and status_of(db, a) == "held"       # lapsed, not yet marked
    assert token_guard.reserve_call(db, rig.sid, get_settings(db, rig.sid), "entry_reading", 5_000)[0] is not None
    assert status_of(db, a) == "expired"                                                       # marked by the next reservation


# ── three different failures ────────────────────────────────────────────────────────────────────────────────────

def call_with(db, rig, send, usage, submitted):
    return token_guard.reserved_call(db, rig.sid, get_settings(db, rig.sid), "contract_review", 1_000, send, lambda: usage,
                                     hold=2_000, submitted_of=lambda: submitted)


def test_a_request_that_never_reached_the_provider_is_unsent_not_a_provider_call(rig, db):
    sent, result, *_ = call_with(db, rig, lambda: None, None, submitted=False)
    row = usage_rows(db, rig)["contract_review"]
    assert (row.ai_calls, row.failed_calls, row.unknown_usage_calls, row.unsent_calls) == (0, 0, 0, 1)
    assert total_tokens(db, rig) == 0 and token_guard.reserved_tokens(db, rig.sid) == 0
    assert db.query(AgentAiReservation).one().status == "released"


def test_a_submitted_request_that_reported_nothing_is_unknown_usage(rig, db):
    call_with(db, rig, lambda: None, None, submitted=True)
    row = usage_rows(db, rig)["contract_review"]
    assert (row.ai_calls, row.failed_calls, row.unknown_usage_calls, row.unsent_calls) == (1, 1, 1, 0)
    assert db.query(AgentAiReservation).one().status == "settled"


def test_usage_that_was_reported_is_counted_even_when_the_request_then_failed(rig, db):
    call_with(db, rig, lambda: None, {"input_tokens": 800, "output_tokens": 20}, submitted=True)
    row = usage_rows(db, rig)["contract_review"]
    assert (row.ai_calls, row.failed_calls, row.unknown_usage_calls, row.input_tokens, row.output_tokens) == (1, 1, 0, 800, 20)


def test_a_failure_before_submission_that_raises_releases_the_hold(rig, db):
    def boom():
        raise RuntimeError("could not even build the request")
    with pytest.raises(RuntimeError):
        call_with(db, rig, boom, None, submitted=False)
    row = usage_rows(db, rig)["contract_review"]
    assert (row.ai_calls, row.unsent_calls, row.unknown_usage_calls) == (0, 1, 0)
    assert token_guard.reserved_tokens(db, rig.sid) == 0


def test_the_claude_wrapper_marks_submission_only_when_the_request_is_made(monkeypatch):
    class Boom:                                               # the API object is built, then the request itself fails
        class beta:
            class messages:
                @staticmethod
                def parse(**kw):
                    raise RuntimeError("down")
        class messages:
            @staticmethod
            def parse(**kw):
                raise RuntimeError("down")
    monkeypatch.setattr(claude, "_client", lambda: Boom())
    assert claude._parse("s", "u", claude.EntryParse) is None and claude.was_submitted() is True
    monkeypatch.setattr(claude, "_client", lambda: (_ for _ in ()).throw(RuntimeError("no client")))
    with pytest.raises(RuntimeError):
        claude._parse("s", "u", claude.EntryParse)
    assert claude.was_submitted() is False


def test_chat_keeps_the_three_failures_apart(client, rig, db, ai_on):
    unsent = ProviderError("timeout")
    unsent.attempts = 0                                       # the deadline had passed before anything was sent
    nousage = ProviderError("unavailable")
    nousage.attempts, nousage.unknown_attempts = 2, 2         # two requests left, neither reported usage
    ai_on.then(unsent, nousage)
    cid = start(client, rig)
    ask(client, rig, cid, "Explain how monitoring is doing", rid="req-kind-0001", expect=504)
    row = usage_rows(db, rig)["chat"]
    assert (row.ai_calls, row.failed_calls, row.unknown_usage_calls, row.unsent_calls) == (0, 0, 0, 1)
    ask(client, rig, cid, "Explain how monitoring is doing", rid="req-kind-0002", expect=503)
    row = usage_rows(db, rig)["chat"]
    assert (row.ai_calls, row.failed_calls, row.unknown_usage_calls, row.unsent_calls) == (1, 1, 2, 1)
    assert token_guard.reserved_tokens(db, rig.sid) == 0 and all(m.reserved_tokens is None for m in db.query(AgentChatMessage))


def test_the_client_counts_only_requests_that_were_really_submitted(sdk, monkeypatch):
    monkeypatch.setattr(openai_client.time, "monotonic", openai_client.time.monotonic)
    with pytest.raises(ProviderError) as e:
        openai_client.respond(instructions="s", input_items=[], user_key="u", deadline=time.monotonic() + 0.2)
    assert e.value.attempts == 0 and e.value.unknown_attempts == 0                  # the deadline passed: nothing was sent
    sdk(sdk_error("500"), sdk_error("500"), sdk_response("ok", i=5, o=1))
    t = go()
    assert t.attempts == 3 and t.unknown_attempts == 2


def test_a_chat_answer_finishing_after_its_reservation_expired_leaves_another_question_alone(client, rig, db, ai_on, monkeypatch):
    cid, other = start(client, rig), start(client, rig)
    seen = {}

    def late(**kw):
        db.expire_all()
        mine = db.query(AgentChatMessage).filter(AgentChatMessage.conversation_id == UUID(cid)).one()
        mine.reserved_until = datetime.utcnow() - timedelta(seconds=1)                  # my hold ran out while I was running
        row = AgentChatMessage(conversation_id=UUID(other), society_id=rig.sid, user_id=rig.admin["user"].id, role="user",
                               content="B", status="pending", request_id="req-other-0001", reserved_tokens=9_000,
                               reserved_until=datetime.utcnow() + timedelta(minutes=5))
        db.add(row)
        db.commit()
        seen["other"] = row.id
        return say("Late but fine.", i=500, o=60)
    monkeypatch.setattr(openai_client, "respond", late)
    ask(client, rig, cid, "Explain how monitoring is doing")
    db.expire_all()
    b = db.get(AgentChatMessage, seen["other"])
    assert (b.reserved_tokens, b.status) == (9_000, "pending")                           # untouched
    assert all(m.reserved_tokens is None for m in db.query(AgentChatMessage).filter(AgentChatMessage.conversation_id == UUID(cid)))
    assert token_guard.spent_this_month(db, rig.sid) == 560
