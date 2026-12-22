"""Token and question limits for the assistant, enforced on the server (the app only mirrors them).

* Per question: at most CHAT_MAX_INPUT_TOKENS_PER_QUESTION estimated input tokens, CHAT_MAX_OUTPUT_TOKENS_PER_QUESTION output
  tokens ADDED UP over every provider request of the question (tool rounds included), and CHAT_MAX_TOKENS_PER_QUESTION in all.
* Per conversation: CHAT_MAX_TOKENS_PER_CONVERSATION tokens and CHAT_MAX_QUESTIONS_PER_CONVERSATION questions.
* Per month: the existing allowance (the LOWER of the plan's and the committee's budget; see assist/token_guard.py).

Before a provider request the question RESERVES its share of the allowance (the reservation is committed, so a simultaneous
question sees it and cannot spend the same tokens); afterwards the reservation is replaced by the tokens the provider
actually reported. Answers from the app's own records reserve and spend nothing."""
from datetime import datetime, timedelta
from typing import Optional
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.modules.accounts_agent.assist import token_guard
from app.modules.accounts_agent.models.agent import AgentSettings
from app.modules.accounts_agent.models.chat import AgentChatConversation, AgentChatMessage
from app.modules.accounts_agent.services.engine import get_settings

MIN_REPLY = 300                       # a question is not started unless this much room is left for the answer

CODES = {
    "conversation_questions": "This conversation has reached its limit of {n} questions. Please start a new conversation.",
    "conversation_tokens": "This conversation has used its AI allowance of {n:,} tokens. Please start a new conversation. "
                           "Questions about your own records can still be answered there without AI.",
}


def question_limit() -> int:
    return max(1, settings.CHAT_MAX_QUESTIONS_PER_CONVERSATION)


def conversation_token_limit() -> int:
    return max(1, settings.CHAT_MAX_TOKENS_PER_CONVERSATION)


def conversation_tokens(conv: AgentChatConversation) -> int:
    return int(conv.input_tokens or 0) + int(conv.output_tokens or 0)


def limit_reached(conv: AgentChatConversation) -> Optional[str]:
    """'conversation_questions' | 'conversation_tokens' | None."""
    if int(conv.question_count or 0) >= question_limit():
        return "conversation_questions"
    if conversation_tokens(conv) >= conversation_token_limit():
        return "conversation_tokens"
    return None


def limit_text(code: str) -> str:
    return CODES[code].format(n=question_limit() if code == "conversation_questions" else conversation_token_limit())


def conversation_usage(conv: Optional[AgentChatConversation]) -> Optional[dict]:
    if conv is None:
        return None
    used = conversation_tokens(conv)
    q = int(conv.question_count or 0)
    return {"tokens": used, "input_tokens": int(conv.input_tokens or 0), "output_tokens": int(conv.output_tokens or 0),
            "token_limit": conversation_token_limit(), "remaining_tokens": max(0, conversation_token_limit() - used),
            "questions": q, "question_limit": question_limit(), "remaining_questions": max(0, question_limit() - q),
            "local_answers": int(conv.local_answers or 0), "ai_answers": int(conv.ai_answers or 0),
            "limit_reached": limit_reached(conv)}


def monthly_usage(db: Session, society_id: UUID) -> dict:
    s = get_settings(db, society_id)
    m = token_guard.summary(db, society_id, s)
    pct = float(m["used_pct"] or 0)
    return {"month": m["month"], "budget": int(m["budget_tokens"]), "spent": int(m["spent_tokens"]),
            "remaining": int(m["left_tokens"]), "used_pct": pct, "committee_budget": int(m["committee_budget"]),
            "ai_allowed": bool(m["entitlement"]["allowed"]),
            "warning": token_guard.usage_level(m["budget_tokens"], m["spent_tokens"])}


def usage_payload(db: Session, society_id: UUID, conv: Optional[AgentChatConversation], last: Optional[dict] = None) -> dict:
    """Everything the screen shows: the month, this conversation, and the latest answer."""
    return {"monthly": monthly_usage(db, society_id), "conversation": conversation_usage(conv), "last_answer": last}


def _held_in_conversation(db: Session, conv_id: UUID, exclude: Optional[UUID], now: datetime) -> int:
    q = (db.query(func.coalesce(func.sum(AgentChatMessage.reserved_tokens), 0))
         .filter(AgentChatMessage.conversation_id == conv_id, AgentChatMessage.reserved_tokens.isnot(None),
                 AgentChatMessage.reserved_until > now))
    if exclude is not None:
        q = q.filter(AgentChatMessage.id != exclude)
    return int(q.scalar() or 0)


def reserve(db: Session, society_id: UUID, conv: AgentChatConversation, um: AgentChatMessage, estimate_in: int) -> tuple:
    """Hold this question's share of the allowance, and COMMIT it, so a simultaneous question cannot spend it too.
    Returns (ok, code, reason, ceiling): `ceiling` is the most this question may use in all (never more than the
    per-question limit, what is left of the month's allowance, or what is left of the conversation's)."""
    s = get_settings(db, society_id)
    if db.get_bind().dialect.name == "postgresql":              # one reservation at a time per society
        db.query(AgentSettings).filter(AgentSettings.society_id == society_id).with_for_update().first()
    now = datetime.utcnow()
    left, code, reason = token_guard.remaining(db, society_id, s)
    conv_left = conversation_token_limit() - conversation_tokens(conv) - _held_in_conversation(db, conv.id, um.id, now)
    ceiling = min(settings.CHAT_MAX_TOKENS_PER_QUESTION, left, conv_left)
    need = estimate_in + MIN_REPLY
    if ceiling < need:
        db.rollback()                                           # nothing was reserved; release the society lock
        if conv_left < min(settings.CHAT_MAX_TOKENS_PER_QUESTION, left) or (left > 0 and conv_left < need):
            return False, "conversation_tokens", limit_text("conversation_tokens"), 0
        return False, code or "over_budget", reason, 0
    um.reserved_tokens = int(ceiling)
    um.reserved_until = now + timedelta(seconds=max(30, settings.CHAT_RESERVATION_SECONDS))
    um.status = "pending"
    db.commit()
    return True, None, None, int(ceiling)


def release(um: Optional[AgentChatMessage]) -> None:
    if um is not None:
        um.reserved_tokens = None
        um.reserved_until = None
