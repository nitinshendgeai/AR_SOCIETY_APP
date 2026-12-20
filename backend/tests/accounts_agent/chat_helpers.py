"""Shared fixtures for the assistant tests. The provider is NEVER contacted: `respond` is replaced by a script of
answers, or (for the client's own retry logic) the SDK object is replaced by a fake that raises real SDK exceptions."""
import uuid
from datetime import date

import httpx2
import openai
import pytest

from app.core.config import settings
from app.models.society import AccountStatus
from app.modules.accounts_agent.chat import guard, openai_client
from app.modules.accounts_agent.chat.openai_client import ProviderError, ToolCall, Turn
from app.modules.accounts_agent.models.agent import AgentFinding, AgentProposal
from tests.accounts_agent.legal_helpers import LRig

API = "/api/v1/accounts-agent/chat"
KEY = "sk-test-DO-NOT-LEAK-1234567890"


def say(text, i=120, o=60):
    return Turn(text=text, input_tokens=i, output_tokens=o, model="test-model")


def call(name, args=None, i=100, o=20, call_id=None):
    import json
    cid = call_id or f"call_{uuid.uuid4().hex[:8]}"
    a = json.dumps(args or {})
    return Turn(calls=[ToolCall(cid, name, a)], items=[{"type": "function_call", "call_id": cid, "name": name,
                                                        "arguments": a}], input_tokens=i, output_tokens=o, model="test-model")


class Script:
    """Stands in for openai_client.respond: hands out the scripted turns in order and records every request."""

    def __init__(self):
        self.turns, self.requests = [], []

    def __call__(self, **kw):
        self.requests.append(kw)
        if not self.turns:
            raise AssertionError("the provider was called more often than scripted")
        t = self.turns.pop(0)
        if isinstance(t, Exception):
            raise t
        return t

    def then(self, *turns):
        self.turns.extend(turns)
        return self

    @property
    def calls(self):
        return len(self.requests)

    def last_input_text(self):
        import json
        return json.dumps(self.requests[-1]["input_items"], default=str)


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(settings, "ACCOUNTS_AGENT_AI_ENABLED", True)
    monkeypatch.setattr(settings, "OPENAI_API_KEY", KEY)
    guard.reset_rate_limits()
    s = Script()
    monkeypatch.setattr(openai_client, "respond", s)
    yield s
    guard.reset_rate_limits()


def make_rig(db, tag="chat", plan="growth"):
    r = LRig(db, tag)
    r.society.account_status = AccountStatus.ACTIVE
    r.society.subscription_plan = plan
    r.society.subscription_expiry_date = date(2099, 1, 1)
    db.commit()
    return r


def finding(db, rig, title="Duplicate payment suspected", explanation="Two payments with the same reference.", n=[0]):
    n[0] += 1
    f = AgentFinding(society_id=rig.sid, category="duplicates", finding_class="confirmed_validation_failure",
                     severity="HIGH", confidence=1.0, rule_code="R-DUP-02", dedupe_key=f"C:{n[0]}:{rig.sid}:{uuid.uuid4().hex}",
                     title=title, explanation=explanation, expected_behaviour="One payment per invoice",
                     actual_behaviour="Two payments", recommended_action="Cancel the duplicate voucher.",
                     transaction_ref=f"V-{n[0]}", status="NEW")
    db.add(f)
    db.commit()
    return f


def proposal(db, rig, f, status="PENDING"):
    p = AgentProposal(society_id=rig.sid, finding_id=f.id, action_type="cancel_voucher", status=status,
                      voucher_fingerprint="x" * 64, title="Cancel the duplicate voucher", explanation="Duplicate of V-1",
                      before_values={"cancelled": False}, after_values={"cancelled": True}, impact={}, executable=True)
    db.add(p)
    db.commit()
    return p


def start(client, rig, who="manager"):
    r = client.post(f"{API}/conversations", json={}, headers=getattr(rig, who)["headers"])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def ask(client, rig, cid, text, who="manager", rid=None, expect=200):
    body = {"content": text}
    if rid:
        body["request_id"] = rid
    r = client.post(f"{API}/conversations/{cid}/messages", json=body, headers=getattr(rig, who)["headers"])
    assert r.status_code == expect, r.text
    return r


# ── real SDK exceptions, for the client's retry logic ────────────────────────────────────────────────────────────

_REQ = httpx2.Request("POST", "https://api.openai.com/v1/responses")


def sdk_error(kind, message="boom sk-test-DO-NOT-LEAK-1234567890 question text", headers=None):
    resp = lambda code, body=None: httpx2.Response(code, request=_REQ, headers=headers or {}, json=body or {})  # noqa: E731
    if kind == "timeout":
        return openai.APITimeoutError(request=_REQ)
    if kind == "connection":
        return openai.APIConnectionError(message=message, request=_REQ)
    if kind == "rate":
        return openai.RateLimitError(message, response=resp(429), body={"code": "rate_limit_exceeded"})
    if kind == "quota":
        return openai.RateLimitError(message, response=resp(429), body={"code": "insufficient_quota"})
    if kind == "auth":
        return openai.AuthenticationError(message, response=resp(401), body={})
    if kind == "bad":
        return openai.BadRequestError(message, response=resp(400), body={})
    if kind == "500":
        return openai.InternalServerError(message, response=resp(500), body={})
    raise ValueError(kind)


class FakeSdk:
    """Replaces openai_client._client(): `responses.create` raises or returns the scripted items and records its kwargs."""

    def __init__(self, *items):
        self.items, self.kwargs = list(items), []
        self.responses = self

    def create(self, **kw):
        self.kwargs.append(kw)
        it = self.items.pop(0)
        if isinstance(it, Exception):
            raise it
        return it


def sdk_response(text="Fine.", i=10, o=5):
    from types import SimpleNamespace as NS
    return NS(model="test-model", status="completed", output=[], output_text=text, incomplete_details=None,
              usage=NS(input_tokens=i, output_tokens=o))
