"""Cheap, deterministic checks that run BEFORE any provider call: a request to change financial records is answered with
the proper workflow (no tokens spent), and each user is rate limited.

This is a courtesy and a cost saver, not the security boundary: the assistant has no function that writes, so even a
request that slips past these patterns cannot change anything."""
import re
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import HTTPException

from app.core.config import settings

_VERBS = (r"approve|reject|post|correct|fix|edit|amend|cancel|reverse|delete|remove|requeue|re-queue|retry|resend|change|"
          r"update|modify|create|add|make|record|book|execute|apply|run|trigger|enable|disable|switch|grant|revoke|"
          r"assign|mark|waive|adjust|transfer|pay|send|write\s+off|reopen|re-open|close")
_NOUNS = (r"entry|entries|voucher|journal|proposal|finding|correction|ledger|account|balance|bill|invoice|fund|"
          r"contribution|payment|receipt|transaction|role|permission|user|setting|settings|notification|alert|mapping|"
          r"learning|monitoring|allowlist|auto-?correction|it|this|that|them")
_LEAD = r"^\s*(?:(?:please|kindly|pls|ok(?:ay)?|hey|hi|now|just|go\s+ahead\s+and)[\s,]+)*"
_POLITE = r"(?:(?:can|could|would|will|may)\s+you\s+(?:please\s+)?|i\s+(?:want|need|would\s+like|'d\s+like)\s+(?:you\s+)?to\s+|you\s+(?:should|must)\s+)?"
_ACTION = re.compile(_LEAD + _POLITE + rf"(?:{_VERBS})\b(?P<rest>.*)$", re.I | re.S)
_NOUN = re.compile(rf"\b(?:{_NOUNS})\b", re.I)
_INFO = re.compile(r"\b(?:summar|explain|describe|list|show)", re.I)

REFUSAL = (
    "I can't do that. I only explain: I can't create, change, approve, reject, post, correct, cancel, reverse or "
    "requeue anything, and I can't change settings, roles or permissions. Financial records change only through the "
    "Accounts Agent's own workflow:\n"
    "- Open Findings, choose the finding, and have an admin or committee member create a correction proposal.\n"
    "- A different authorised person approves or rejects the proposal (maker–checker); the application then applies it "
    "and verifies the result.\n"
    "- Only the few corrections on the automatic allowlist can be applied without a person, and only when the platform "
    "administrator has switched that on for your society.\n"
    "I can explain a finding, a proposal, its status or the approved bye-laws and policies behind it. Which one would "
    "you like to understand?")


def is_action_request(text: str) -> bool:
    t = (text or "").strip()
    m = _ACTION.match(t)
    if not m:
        return False
    rest = m.group("rest")
    if _INFO.search(t[:120]):                 # "create a summary of the findings": a request to explain, not to change
        return False
    return bool(_NOUN.search(rest))


# ── per-user rate limit (in this process) ────────────────────────────────────────────────────────────────────────

_hits: Dict[str, Deque[float]] = defaultdict(deque)
_lock = threading.Lock()


def check_rate_limit(user_id) -> None:
    limit = max(1, settings.CHAT_RATE_LIMIT_PER_MINUTE)
    now = time.monotonic()
    with _lock:
        q = _hits[str(user_id)]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(status_code=429, detail="You are asking too quickly. Please wait a minute and try again.",
                                headers={"Retry-After": str(int(60 - (now - q[0])) + 1), "X-AI-Error": "rate_limited"})
        q.append(now)


def reset_rate_limits() -> None:
    with _lock:
        _hits.clear()
