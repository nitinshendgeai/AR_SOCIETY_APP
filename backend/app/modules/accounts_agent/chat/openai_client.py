"""The one place that talks to OpenAI (Responses API, official `openai` SDK).

* The key is read from server settings only. It is never logged, returned or put in an error: failures are reduced to a
  `ProviderError` with a generic kind, and the provider's own message is dropped.
* Bounded: a timeout per request, a deadline for the whole answer, and a few retries for TRANSIENT failures only
  (timeouts, connection errors, 5xx, a rate limit that is not an exhausted quota). A wrong key, a bad request or an
  exhausted quota is never retried.
* Stateless: `store=False`; nothing is kept at the provider for later use. Only the question, the recent turns and the
  trimmed results of the read-only functions are sent; never a database handle, a society id, a name or an email. The
  provider gets an opaque per-user hash for its abuse monitoring.
* Optional: any failure raises `ProviderError`; the caller answers without AI. Nothing else in the Accounts Agent imports
  this module, so an outage cannot touch monitoring, the worker or notifications."""
import hashlib
import hmac
import logging
import time
from dataclasses import dataclass, field
from typing import List, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

TRANSIENT = {"timeout", "unavailable", "rate_limited", "server_error"}
_sleep = time.sleep                      # replaced in tests
_BACKOFF = (0.5, 1.5, 3.0)
_MAX_RETRY_AFTER = 5.0


class ProviderError(Exception):
    """kind: not_configured | auth | quota | bad_request | timeout | unavailable | rate_limited | server_error | provider_error"""

    def __init__(self, kind: str, status: Optional[int] = None, retry_after: Optional[float] = None):
        super().__init__(kind)               # never the provider's message: it could echo request content
        self.kind, self.status, self.retry_after = kind, status, retry_after


@dataclass
class ToolCall:
    call_id: str
    name: str
    arguments: str


@dataclass
class Turn:
    text: str = ""
    calls: List[ToolCall] = field(default_factory=list)
    items: List[dict] = field(default_factory=list)       # what to send back before the function results
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    truncated: bool = False                                # the reply hit the output cap


def configured() -> bool:
    """AI is switched on for the deployment, a key is set and the SDK is installed. Says nothing about a society's plan."""
    if not settings.ACCOUNTS_AGENT_AI_ENABLED or not (settings.OPENAI_API_KEY or "").strip():
        return False
    try:
        import openai  # noqa: F401
    except ImportError:
        return False
    return True


def safety_identifier(user_id) -> str:
    """An opaque, stable id for one user, so the provider can tell users apart without learning who they are."""
    key = (settings.SECRET_KEY or "x").encode()
    return "dux-" + hmac.new(key, str(user_id).encode(), hashlib.sha256).hexdigest()[:32]


def _client():
    import openai
    # Our own retry loop (below) decides what is transient; the SDK must not retry on its own.
    return openai.OpenAI(api_key=settings.OPENAI_API_KEY, timeout=settings.OPENAI_TIMEOUT_SECONDS, max_retries=0)


def _classify(exc: Exception) -> ProviderError:
    import openai
    if isinstance(exc, openai.APITimeoutError):
        return ProviderError("timeout")
    if isinstance(exc, openai.APIConnectionError):
        return ProviderError("unavailable")
    status = getattr(exc, "status_code", None)
    if isinstance(exc, openai.RateLimitError):
        code = (getattr(exc, "code", None) or "")
        if code == "insufficient_quota":
            return ProviderError("quota", status)          # money, not speed: waiting does not help
        retry_after = None
        try:
            retry_after = float(exc.response.headers.get("retry-after"))
        except (AttributeError, TypeError, ValueError):
            pass
        return ProviderError("rate_limited", status, retry_after)
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return ProviderError("auth", status)
    if isinstance(exc, openai.InternalServerError) or (status is not None and status >= 500):
        return ProviderError("server_error", status)
    if isinstance(exc, (openai.BadRequestError, openai.NotFoundError, openai.UnprocessableEntityError,
                        openai.ConflictError)):
        return ProviderError("bad_request", status)
    return ProviderError("provider_error", status)


def _parse(resp) -> Turn:
    turn = Turn(model=str(getattr(resp, "model", "") or settings.OPENAI_MODEL))
    if getattr(resp, "status", "completed") == "failed":
        raise ProviderError("provider_error")
    for item in getattr(resp, "output", None) or []:
        if getattr(item, "type", "") == "function_call":
            turn.calls.append(ToolCall(item.call_id, item.name, item.arguments or "{}"))
            # Sent back without the provider's own ids/reasoning: a plain "I called f with these arguments" record.
            turn.items.append({"type": "function_call", "call_id": item.call_id, "name": item.name,
                               "arguments": item.arguments or "{}"})
    if not turn.calls:
        turn.text = (getattr(resp, "output_text", "") or "").strip()
    usage = getattr(resp, "usage", None)
    if usage is not None:
        turn.input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        turn.output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
    details = getattr(resp, "incomplete_details", None)
    turn.truncated = getattr(resp, "status", "") == "incomplete" and \
        getattr(details, "reason", "") == "max_output_tokens"
    return turn


def respond(*, instructions: str, input_items: list, tools: Optional[list] = None, tool_choice: str = "auto",
            user_key: str, deadline: float) -> Turn:
    """One model step with bounded retries. `deadline` is a time.monotonic() value for the whole answer."""
    if not configured():
        raise ProviderError("not_configured")
    kwargs = dict(model=settings.OPENAI_MODEL, instructions=instructions, input=input_items, store=False,
                  max_output_tokens=settings.OPENAI_MAX_OUTPUT_TOKENS, safety_identifier=user_key)
    if tools:
        kwargs.update(tools=tools, tool_choice=tool_choice, parallel_tool_calls=False)
    attempts = max(0, int(settings.OPENAI_MAX_RETRIES)) + 1
    last: Optional[ProviderError] = None
    for n in range(attempts):
        remaining = deadline - time.monotonic()
        if remaining <= 1.0:
            raise last or ProviderError("timeout")
        try:
            kwargs["timeout"] = min(settings.OPENAI_TIMEOUT_SECONDS, remaining)
            return _parse(_client().responses.create(**kwargs))
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001 — reduced to a generic kind; the message is never kept
            last = _classify(exc)
            logger.warning("[accounts-agent] assistant provider request failed: kind=%s status=%s attempt=%s",
                           last.kind, last.status, n + 1)
            if last.kind not in TRANSIENT or n + 1 >= attempts:
                raise last
            wait = min(last.retry_after, _MAX_RETRY_AFTER) if last.retry_after else _BACKOFF[min(n, len(_BACKOFF) - 1)]
            if deadline - time.monotonic() <= wait + 1.0:
                raise last
            _sleep(wait)
    raise last or ProviderError("provider_error")
