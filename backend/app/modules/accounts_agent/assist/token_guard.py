"""Think twice before spending AI tokens.

Every place that could call the AI goes through here first:

1. **Reuse** — the same question on the same clauses was answered before: the kept answer is returned (no tokens).
2. **Subscription** — the society's plan must include AI (entitlement.py): an expired, suspended or cancelled
   subscription, an ended trial or a plan without AI means no request at all.
3. **Budget** — the plan's allowance (a month, or the whole trial) and the committee's own lower monthly budget
   (Accounts Agent → Learning & settings) must both have room: otherwise the app answers from its own data and says
   why.
3. **Record** — every request sent is counted with the tokens it actually used, and so is every request *not* sent
   (answered from the app's data, reused, or over budget), so the committee can see what the AI costs and saves.

Nothing here talks to the AI; it only decides and counts.
"""
import logging
from datetime import datetime, timedelta
from typing import Callable, NamedTuple, Optional
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.accounts_agent.assist import entitlement as plans
from app.modules.accounts_agent.models.agent import AgentAiAnswer, AgentAiReservation, AgentAiUsage, AgentSettings
from app.modules.accounts_agent.models.chat import AgentChatMessage
from app.utils.local_time import society_today

FEATURES = {"bylaw_answer": "Bye-law answers", "entry_reading": "Reading entry descriptions",
            "contract_review": "Contract reviews",
            "chat": "Assistant conversations"}
DEFAULT_BUDGET = 300_000
THRESHOLDS = (75, 90, 100)    # percent of the month's allowance at which the committee is told
logger = logging.getLogger(__name__)
KEEP_FOR_DAYS = 90            # a kept answer older than this is asked afresh (the library may have been corrected)


def month_of(db: Session, society_id: UUID) -> str:
    return society_today(db, society_id).strftime("%Y-%m")


def _row(db: Session, society_id: UUID, feature: str) -> AgentAiUsage:
    month = month_of(db, society_id)
    find = lambda: (db.query(AgentAiUsage).filter(AgentAiUsage.society_id == society_id, AgentAiUsage.month == month,  # noqa: E731
                                                  AgentAiUsage.feature == feature).first())
    row = find()
    if row is None:
        row = AgentAiUsage(society_id=society_id, month=month, feature=feature, ai_calls=0, input_tokens=0,
                           output_tokens=0, reused_answers=0, answered_locally=0, over_budget=0, not_included=0,
                           failed_calls=0)
        try:
            with db.begin_nested():                    # two requests creating the month's first row: the loser reads the winner's
                db.add(row)
                db.flush()
        except IntegrityError:
            row = find()
    return row


def spent_this_month(db: Session, society_id: UUID) -> int:
    month = month_of(db, society_id)
    total = (db.query(func.coalesce(func.sum(AgentAiUsage.input_tokens + AgentAiUsage.output_tokens), 0))
             .filter(AgentAiUsage.society_id == society_id, AgentAiUsage.month == month).scalar())
    return int(total or 0)


def spent_since(db: Session, society_id: UUID, since) -> int:
    """Tokens spent from the month of [since] on (a trial's allowance covers the whole trial)."""
    q = (db.query(func.coalesce(func.sum(AgentAiUsage.input_tokens + AgentAiUsage.output_tokens), 0))
         .filter(AgentAiUsage.society_id == society_id))
    if since is not None:
        q = q.filter(AgentAiUsage.month >= since.strftime("%Y-%m"))
    return int(q.scalar() or 0)


def reserved_tokens(db: Session, society_id: UUID, now: Optional[datetime] = None) -> int:
    """Tokens held back for assistant questions that are being answered right now (their reservation has not expired).
    They count against the allowance like spent tokens, so simultaneous requests cannot spend the same remainder."""
    now = now or datetime.utcnow()
    chat = (db.query(func.coalesce(func.sum(AgentChatMessage.reserved_tokens), 0))
            .filter(AgentChatMessage.society_id == society_id, AgentChatMessage.reserved_tokens.isnot(None),
                    AgentChatMessage.reserved_until > now).scalar())
    # The other features hold theirs as reservation rows (reserve_call); same allowance, same arithmetic. A reservation whose
    # time ran out frees its tokens for others whether or not it was marked expired yet.
    others = (db.query(func.coalesce(func.sum(AgentAiReservation.tokens), 0))
              .filter(AgentAiReservation.society_id == society_id, AgentAiReservation.status == "held",
                      AgentAiReservation.expires_at > now).scalar())
    return int(chat or 0) + int(others or 0)


def remaining(db: Session, society_id: UUID, settings) -> tuple:
    """(tokens that may still be committed now, counter to note when none, reason). The LOWER of the plan's allowance
    (the whole trial, or the calendar month) and the committee's own monthly budget, less what is spent and reserved."""
    ent = plans.entitlement(db, society_id, settings, today=society_today(db, society_id))
    if not ent["allowed"]:
        return 0, "not_included", ent["reason"] or "AI is not part of this society's subscription."
    held = reserved_tokens(db, society_id)
    month = spent_this_month(db, society_id)
    plan_spent = spent_since(db, society_id, ent["since"]) if ent["period"] == "trial" else month
    committee = budget_of(settings)
    left = min(ent["tokens"] - plan_spent - held, (committee - month - held) if committee > 0 else 0)
    return (left, None, None) if left > 0 else (0, "over_budget", "The AI allowance is used up.")


def check(db: Session, society_id: UUID, settings, estimate: int) -> tuple:
    """May a request of about [estimate] tokens be sent? (ok, counter to note when not, message for the reader)."""
    ent = plans.entitlement(db, society_id, settings, today=society_today(db, society_id))
    held = reserved_tokens(db, society_id)                 # questions being answered right now already hold their share
    if not ent["allowed"]:
        return False, "not_included", (ent["reason"] or "AI is not part of this society's subscription.") + \
            " The clauses are listed without AI wording."
    if ent["period"] == "trial":
        if spent_since(db, society_id, ent["since"]) + held + max(0, estimate) > ent["tokens"]:
            return False, "over_budget", ("The free trial's AI allowance is used up, so the clauses are listed "
                                          "without AI wording. It comes back when the society is put on a plan.")
    elif spent_this_month(db, society_id) + held + max(0, estimate) > ent["tokens"]:
        return False, "over_budget", (f"This month's AI allowance in the {ent['plan_label']} plan is used up, so the "
                                      "clauses are listed without AI wording.")
    if not within_budget(db, society_id, settings, estimate + held):
        return False, "over_budget", ("This month's AI budget is used up, so the clauses are listed without AI "
                                      "wording. The committee can raise it in Accounts Agent → Learning & settings.")
    return True, None, None


def budget_of(settings) -> int:
    b = getattr(settings, "ai_monthly_token_budget", None)
    return DEFAULT_BUDGET if b is None else int(b)


def within_budget(db: Session, society_id: UUID, settings, estimate: int) -> bool:
    """True when [estimate] more tokens still fit in this month's budget. A budget of 0 means 'never call the AI'."""
    budget = budget_of(settings)
    return budget > 0 and spent_this_month(db, society_id) + max(0, estimate) <= budget


def estimate_tokens(*texts: str, reply: int = 600) -> int:
    """A rough count before sending (about 3.5 characters a token for English, fewer for Devanagari) plus the reply."""
    chars = sum(len(t or "") for t in texts)
    return int(chars / 3.0) + reply


def _add(db: Session, row: AgentAiUsage, **deltas: int) -> None:
    """Add to the row's counters in the database itself (`col = col + n`), so two simultaneous requests cannot overwrite each
    other's count, then reload them (the session may not autoflush)."""
    for name, n in deltas.items():
        setattr(row, name, func.coalesce(getattr(AgentAiUsage, name), 0) + int(n))
    db.flush()
    db.expire(row, list(deltas))


def note(db: Session, society_id: UUID, feature: str, what: str) -> None:
    """Count a request that was NOT sent: what ∈ {'reused_answers', 'answered_locally', 'over_budget',
    'not_included'}."""
    _add(db, _row(db, society_id, feature), **{what: 1})


def record_call(db: Session, society_id: UUID, feature: str, usage: Optional[dict], ok: bool, unknown: int = 0) -> None:
    """Count a request that WAS sent, with the tokens the API reported (cache reads and writes included). A request for which
    the provider reported nothing is counted apart (`unknown_usage_calls`), never as a free request; [unknown] adds further
    attempts of the same request that failed without any report."""
    deltas = {"ai_calls": 1, "failed_calls": 0 if ok else 1}
    if usage:
        deltas.update(input_tokens=int(usage.get("input_tokens") or 0), output_tokens=int(usage.get("output_tokens") or 0))
    elif not unknown:
        unknown = 1                                    # sent, and nothing reported: not a free request
    if unknown:
        deltas["unknown_usage_calls"] = int(unknown)
    _add(db, _row(db, society_id, feature), **deltas)
    if usage:
        try:                                           # never lets a notification problem undo the usage that was just counted
            warn_thresholds(db, society_id)
        except Exception:  # noqa: BLE001
            logger.exception("[accounts-agent] could not check the AI allowance warning levels society=%s", society_id)


HOLD_SECONDS = 300            # a hold on the allowance lapses after this, so a crashed request cannot lock it for good


class Held(NamedTuple):
    """A request's hold on the allowance: its own reservation id (the only key that may settle or release it)."""
    id: UUID
    tokens: int


def expire_stale(db: Session, society_id: UUID, now: Optional[datetime] = None) -> int:
    """Mark this society's lapsed holds `expired` (one atomic UPDATE; only rows still `held`). Their tokens were already free
    to others; marking them keeps the table honest. A request that comes back later can still settle ITS reservation."""
    n = (db.query(AgentAiReservation)
         .filter(AgentAiReservation.society_id == society_id, AgentAiReservation.status == "held",
                 AgentAiReservation.expires_at <= (now or datetime.utcnow()))
         .update({"status": "expired"}, synchronize_session=False))
    return int(n or 0)


def _close(db: Session, reservation_id: UUID, status: str, **values) -> bool:
    """Move ONE reservation, by its id, from held/expired to [status]. One atomic UPDATE: a second settlement or release of
    the same reservation, or a settlement racing an expiry, finds nothing to change and gets False. Never touches another
    reservation, and never uses a counter or a timestamp to decide whose it is."""
    n = (db.query(AgentAiReservation)
         .filter(AgentAiReservation.id == reservation_id, AgentAiReservation.status.in_(("held", "expired")))
         .update({"status": status, "settled_at": datetime.utcnow(), **values}, synchronize_session=False))
    return n == 1


def reserve_call(db: Session, society_id: UUID, settings, feature: str, estimate: int, hold: Optional[int] = None) -> tuple:
    """Hold tokens of the allowance for ONE request about to be sent, and COMMIT the hold, so a simultaneous request of any
    feature (assistant, bye-law answer, entry reading, contract review) sees it. Returns (Held or None, counter to note
    when refused, message for the reader). Pair with settle_call() or release_call(), by the Held id. The request is admitted
    when [estimate] fits; what is held is the larger [hold], the most the request can use (input plus its whole reply cap)."""
    if db.get_bind().dialect.name == "postgresql":              # one hold at a time per society, across every feature
        db.query(AgentSettings).filter(AgentSettings.society_id == society_id).with_for_update().first()
    estimate = max(1, int(estimate))
    ok, code, message = check(db, society_id, settings, estimate)
    if not ok:
        db.commit()                                             # nothing was held; end the transaction (the society lock) and
        return None, code, message                              # keep the caller's pending counters, as a successful hold does
    now = datetime.utcnow()
    expire_stale(db, society_id, now)
    held = max(estimate, int(hold or 0))
    r = AgentAiReservation(society_id=society_id, feature=feature, tokens=held, status="held",
                           expires_at=now + timedelta(seconds=HOLD_SECONDS))
    db.add(r)
    db.flush()
    rid = r.id
    db.commit()
    return Held(rid, held), None, None


def settle_call(db: Session, society_id: UUID, feature: str, held: Held, usage: Optional[dict], ok: bool) -> bool:
    """The request WAS submitted: close ITS reservation and count what the provider reported (or, when it reported nothing, a
    distinct unknown-usage count) in one transaction. Returns False, recording nothing, when the reservation was already
    settled or released (a duplicate settlement). A late settlement after expiry records this request's usage; it changes no
    other request's reservation."""
    if not _close(db, held.id, "settled", input_tokens=int((usage or {}).get("input_tokens") or 0),
                  output_tokens=int((usage or {}).get("output_tokens") or 0)):
        db.commit()
        return False
    record_call(db, society_id, feature, usage, ok=ok)
    db.commit()
    return True


def release_call(db: Session, society_id: UUID, feature: str, held: Held) -> bool:
    """The request was allowed and held but never submitted to the provider: free ITS reservation, count it as unsent (not as
    a provider call, not as unknown usage). False when it was already settled or released."""
    if not _close(db, held.id, "released"):
        db.commit()
        return False
    note(db, society_id, feature, "unsent_calls")
    db.commit()
    return True


def reserved_call(db: Session, society_id: UUID, settings, feature: str, estimate: int, send: Callable,
                  usage_of: Callable, hold: Optional[int] = None, submitted_of: Optional[Callable] = None) -> tuple:
    """The one way a non-assistant AI feature sends a request: hold the estimate, send, then replace the hold with the
    provider's reported usage (also when the request fails or raises). Three different outcomes are kept apart: never
    submitted (released, counted as unsent), submitted with no usage reported (unknown usage), and usage reported (counted,
    even when the request then failed). Returns (sent, result, counter, message): when the request was not allowed, sent is
    False and counter/message say why (the caller counts it with note())."""
    held, code, message = reserve_call(db, society_id, settings, feature, estimate, hold)
    if held is None:
        return False, None, code, message
    result = usage = None
    try:
        result = send()
    except BaseException:
        db.rollback()
        usage = usage_of()
        if usage is None and submitted_of is not None and not submitted_of():
            release_call(db, society_id, feature, held)
        else:
            settle_call(db, society_id, feature, held, usage, ok=False)
        raise
    usage = usage_of()
    if result is None and usage is None and submitted_of is not None and not submitted_of():
        release_call(db, society_id, feature, held)               # allowed and held, but nothing reached the provider
    else:
        settle_call(db, society_id, feature, held, usage, ok=result is not None)
    return True, result, None, None


def usage_level(budget: int, spent: int) -> Optional[int]:
    """The highest warning level (75, 90 or 100) that [spent] has reached of [budget], or None."""
    if not budget or budget <= 0:
        return None
    pct = 100.0 * spent / budget
    return max((t for t in THRESHOLDS if pct >= t), default=None)


def warn_thresholds(db: Session, society_id: UUID) -> Optional[int]:
    """Tell the committee when the month's allowance passes 75%, 90% and 100%. Only the highest level reached is queued, and
    the same level in the same month is never queued twice (the notification job is idempotent per month and level).
    Joins the caller's transaction. Returns the level reached, or None."""
    from app.modules.accounts_agent.services import notify
    from app.modules.accounts_agent.services.engine import get_settings
    m = summary(db, society_id, get_settings(db, society_id))
    level = usage_level(m["budget_tokens"], m["spent_tokens"])
    if level is not None:
        notify.notify_ai_budget(db, society_id, level, m["month"], m["spent_tokens"], m["budget_tokens"], commit=False)
    return level


def reuse(db: Session, society_id: UUID, feature: str, key: str) -> Optional[dict]:
    a = (db.query(AgentAiAnswer)
         .filter(AgentAiAnswer.society_id == society_id, AgentAiAnswer.feature == feature, AgentAiAnswer.key == key)
         .first())
    if a is None:
        return None
    if a.created_at and (datetime.utcnow() - a.created_at).days > KEEP_FOR_DAYS:
        db.delete(a)
        db.flush()
        return None
    a.hits = (a.hits or 0) + 1
    a.last_used_at = datetime.utcnow()
    return dict(a.payload or {})


def keep(db: Session, society_id: UUID, feature: str, key: str, payload: dict) -> None:
    a = (db.query(AgentAiAnswer)
         .filter(AgentAiAnswer.society_id == society_id, AgentAiAnswer.feature == feature, AgentAiAnswer.key == key)
         .first())
    if a is None:
        db.add(AgentAiAnswer(society_id=society_id, feature=feature, key=key, payload=payload, hits=0))
    else:
        a.payload = payload
    db.flush()


def forget_answers(db: Session, society_id: UUID) -> int:
    """Drop every kept answer (after the bye-laws in the library change)."""
    n = db.query(AgentAiAnswer).filter(AgentAiAnswer.society_id == society_id).delete(synchronize_session=False)
    db.flush()
    return int(n or 0)


def summary(db: Session, society_id: UUID, settings) -> dict:
    """This month's spend and savings, for the Learning & settings screen."""
    month = month_of(db, society_id)
    rows = (db.query(AgentAiUsage)
            .filter(AgentAiUsage.society_id == society_id, AgentAiUsage.month == month).all())
    by_feature = []
    totals = {k: 0 for k in ("ai_calls", "input_tokens", "output_tokens", "reused_answers", "answered_locally",
                             "over_budget", "not_included", "failed_calls", "unknown_usage_calls", "unsent_calls")}
    for r in rows:
        d = {k: int(getattr(r, k) or 0) for k in totals}
        for k in totals:
            totals[k] += d[k]
        by_feature.append({"feature": r.feature, "label": FEATURES.get(r.feature, r.feature), **d})
    spent = totals["input_tokens"] + totals["output_tokens"]
    ent = plans.entitlement(db, society_id, settings, today=society_today(db, society_id))
    committee = budget_of(settings)
    if not ent["allowed"]:
        budget, period_spent = 0, spent
    elif ent["period"] == "trial":
        period_spent = spent_since(db, society_id, ent["since"])
        budget = min(committee, ent["tokens"]) if committee else 0
    else:
        period_spent = spent
        budget = min(committee, ent["tokens"])
    asked = (totals["ai_calls"] + totals["reused_answers"] + totals["answered_locally"] + totals["over_budget"]
             + totals["not_included"])
    without_ai = asked - totals["ai_calls"]
    kept = db.query(func.count(AgentAiAnswer.id)).filter(AgentAiAnswer.society_id == society_id).scalar() or 0
    return {"month": month, "budget_tokens": budget, "spent_tokens": period_spent, "spent_this_month": spent,
            "left_tokens": max(0, budget - period_spent),
            "used_pct": round(100 * period_spent / budget, 1) if budget else 0.0,
            "committee_budget": committee,
            "entitlement": {**ent, "since": ent["since"].isoformat() if ent["since"] else None},
            "requests": asked, "answered_without_ai": without_ai,
            "without_ai_pct": round(100 * without_ai / asked, 1) if asked else 0.0,
            "kept_answers": int(kept), **totals,
            "by_feature": sorted(by_feature, key=lambda x: x["feature"])}
