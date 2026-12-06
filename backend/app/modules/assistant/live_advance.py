"""Live answers about developer maintenance advances, read from the society's own records.

This is the one place the Help Assistant looks at figures, and it is deliberately narrow:
  * only for a person who holds `view_developer_advance`, and only inside their own society (a platform admin must name
    one); the society id never comes from the question;
  * only three kinds of question (a flat's advance, what the developer still owes, why a bill was not adjusted);
  * every figure is read from the same tables the application's own screens read, inside `read_only_session`, and
    nothing is calculated by a language model: the wording is fixed text with the numbers filled in;
  * a question the code does not recognise is not answered here: it goes on to the manual search as before.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import List, Optional, Tuple
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.flat import Flat
from app.models.resident import Resident
from app.modules.assistant.diagnostics import read_only_session
from app.modules.billing.models.billing import MaintenanceBill
from app.modules.developer_advance import help_content as hc
from app.modules.developer_advance.models.developer_advance import (
    ACTIVE_STATUSES, BOOKED_STATUSES, DeveloperAdvanceAdjustment, DeveloperAdvanceRecord, DeveloperRecovery,
    DeveloperRecoveryAllocation, DeveloperAdvanceBatch,
)
from app.modules.developer_advance.services.adjustment import OPEN_STATUSES, bill_period
from app.modules.developer_advance.services.common import flat_label, money
from app.modules.developer_advance.services.recovery import recoverable_outstanding, unapplied_amount
from app.services.flat_lookup import FlatLookup

ZERO = Decimal("0.00")
PERMISSION = "view_developer_advance"

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_MONTH_RE = re.compile(r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
                       r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b(?:\s+(20\d\d))?", re.I)
_FLAT_RE = re.compile(r"\b(?:flat|unit|room)?\s*([A-Za-z][A-Za-z0-9]{0,9})\s*[-/ ]?\s*(\d{1,5}[A-Za-z]?)\b", re.I)

_PROCEDURAL = re.compile(r"^\s*(how(?! much| many)|where|what is the (process|procedure|way)|steps? to|can i|should i|who can)\b", re.I)
_TOPIC = re.compile(r"\b(advance|advances|developer|builder|recoverable|recovery)\b", re.I)
_NOT_ADJUSTED = re.compile(r"(not|n't|never|no)\b.{0,40}\b(adjust\w*|settle\w*|appl\w*|use[ds]?|deduct\w*)\b|"
                           r"\b(adjust\w*|settle\w*)\b.{0,30}\b(not|n't|never)\b|why.{0,30}(still|full).{0,20}(bill|due|outstanding)", re.I)
_DEV_OUTSTANDING = re.compile(r"\b(developer|builder)\b.{0,50}\b(outstanding|owe[sd]?|still|pending|due)\b|"
                              r"\b(outstanding|owe[sd]?)\b.{0,40}\b(developer|builder)\b|\bhow much\b.{0,40}\b(developer|builder)\b", re.I)
_FLAT_ADVANCE = re.compile(r"\b(advance|credit)\b", re.I)


@dataclass
class LiveAnswer:
    kind: str                                  # flat_advance | developer_outstanding | bill_not_adjusted | need_flat
    answer: str
    facts: List[dict] = field(default_factory=list)
    explain: Optional[str] = None              # id of a standing explanation in help_content


def intent_of(question: str) -> Optional[str]:
    """Which live question this is, or None. Procedural and definition questions ("how do I…", "what is…") are never live;
    a question is live only when it asks about particular figures, a flat or a bill."""
    q = question.strip()
    if _PROCEDURAL.search(q) or re.match(r"^\s*what (is|are|does)\b", q, re.I) and not _FLAT_RE.search(q):
        return None
    if _NOT_ADJUSTED.search(q) and re.search(r"\badjust\w*", q, re.I) and (_MONTH_RE.search(q) or re.search(r"\bbill\b", q, re.I)):
        return "bill_not_adjusted"
    if _DEV_OUTSTANDING.search(q):
        return "developer_outstanding"
    if _TOPIC.search(q) and _FLAT_ADVANCE.search(q) and re.search(r"\b(remain\w*|balance|left|showing|available|how much)\b", q, re.I):
        return "flat_advance"
    return None


def _inr(v) -> str:
    d = money(v)
    whole, frac = f"{abs(d):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts) + "," + tail
    return f"{'-' if d < 0 else ''}₹{whole}.{frac}"


def find_flat(db: Session, society_id: UUID, question: str) -> Optional[Flat]:
    lookup = FlatLookup(db, society_id)
    for m in _FLAT_RE.finditer(question):
        wing, number = m.group(1), m.group(2)
        if wing.lower() in _MONTHS or wing.lower() in ("fy", "rs", "inr", "flat", "unit", "room", "of", "in", "no"):
            continue
        try:
            return lookup.find(wing, number)
        except ValueError:
            continue
    m = re.search(r"\b(?:flat|unit)\s+(\d{1,5}[A-Za-z]?)\b", question, re.I)
    if m:
        try:
            return lookup.find("", m.group(1))
        except ValueError:
            return None
    return None


def _month_of(question: str) -> Tuple[Optional[int], Optional[int]]:
    m = _MONTH_RE.search(question)
    if not m:
        return None, None
    return _MONTHS[m.group(1).lower()[:3]], int(m.group(2)) if m.group(2) else None


def _records(db: Session, society_id: UUID, flat_id: UUID) -> List[DeveloperAdvanceRecord]:
    return (db.query(DeveloperAdvanceRecord).filter(DeveloperAdvanceRecord.society_id == society_id,
            DeveloperAdvanceRecord.flat_id == flat_id).order_by(DeveloperAdvanceRecord.original_payment_date).all())


def _period(r: DeveloperAdvanceRecord) -> str:
    return f"{r.start_period:%b %Y} to {r.end_period:%b %Y}"


def _flat_advance(db: Session, society_id: UUID, flat: Flat) -> LiveAnswer:
    label = flat_label(flat)
    recs = _records(db, society_id, flat.id)
    if not recs:
        return LiveAnswer("flat_advance", f"{label} has no developer advance on record, so it has no advance credit to adjust against bills.")
    lines, facts = [], []
    total_orig = total_adj = total_left = ZERO
    for r in recs:
        adjusted = (money(r.recognised_amount) - money(r.remaining_amount)) if r.status in (*BOOKED_STATUSES, "REVERSED") else ZERO
        if r.status in BOOKED_STATUSES:
            total_orig += money(r.recognised_amount)
            total_adj += adjusted
            total_left += money(r.remaining_amount)
        what = {"POSTED": "posted", "PARTIALLY_ADJUSTED": "posted, partly used", "FULLY_ADJUSTED": "posted, fully used"}.get(r.status, r.status.lower().replace("_", " "))
        lines.append(f"- {r.original_payment_date:%d %b %Y}, reference {r.payment_reference or 'none'}: {_inr(r.recognised_amount)} "
                     f"for {_period(r)} ({what}); used {_inr(adjusted)}, remaining {_inr(r.remaining_amount) if r.status in BOOKED_STATUSES else 'not in the books'}.")
        facts.append({"advance": str(r.id), "status": r.status, "recognised": str(money(r.recognised_amount)),
                      "remaining": str(money(r.remaining_amount))})
    adjs = (db.query(DeveloperAdvanceAdjustment).filter(DeveloperAdvanceAdjustment.society_id == society_id,
            DeveloperAdvanceAdjustment.flat_id == flat.id).order_by(DeveloperAdvanceAdjustment.adjusted_on).all())
    live = [a for a in adjs if a.reversed_at is None]
    rev = [a for a in adjs if a.reversed_at is not None]
    bills = {b.id: b for b in db.query(MaintenanceBill).filter(MaintenanceBill.id.in_([a.bill_id for a in adjs])).all()} if adjs else {}
    adj_lines = []
    for a in live:
        b = bills.get(a.bill_id)
        adj_lines.append(f"- {_inr(a.amount)} on bill {b.invoice_number if b else ''} on {a.adjusted_on:%d %b %Y}")
    rev_lines = [f"- {_inr(a.amount)} adjusted on {a.adjusted_on:%d %b %Y} was reversed ({a.reversal_reason or 'no reason recorded'})" for a in rev]
    text = (f"{label} — original advance recognised {_inr(total_orig)}; used against bills {_inr(total_adj)}; "
            f"remaining advance balance {_inr(total_left)}.\n" + "\n".join(lines))
    if adj_lines:
        text += "\nAdjustments posted:\n" + "\n".join(adj_lines)
    if rev_lines:
        text += "\nReversed adjustments:\n" + "\n".join(rev_lines)
    text += f"\nThe remaining balance is what the resident can still use against bills; it is {_inr(total_orig)} less {_inr(total_adj)} used."
    return LiveAnswer("flat_advance", text, facts, explain="advance_vs_recoverable")


def _developer_outstanding(db: Session, society_id: UUID, flat: Optional[Flat]) -> LiveAnswer:
    q = db.query(DeveloperAdvanceRecord).filter(DeveloperAdvanceRecord.society_id == society_id,
                                                DeveloperAdvanceRecord.status.in_(BOOKED_STATUSES))
    scope = "your society"
    if flat is not None:
        q = q.filter(DeveloperAdvanceRecord.flat_id == flat.id)
        scope = flat_label(flat)
    recs = q.all()
    recognised = sum((money(r.recognised_amount) for r in recs), ZERO)
    outstanding = sum((recoverable_outstanding(db, r) for r in recs), ZERO)
    alloc = db.query(DeveloperRecoveryAllocation, DeveloperRecovery.kind).join(
        DeveloperRecovery, DeveloperRecovery.id == DeveloperRecoveryAllocation.recovery_id).filter(
        DeveloperRecoveryAllocation.society_id == society_id, DeveloperRecoveryAllocation.reversed_at.is_(None),
        DeveloperRecoveryAllocation.advance_id.in_([r.id for r in recs]) if recs else False)
    recovered = settled = ZERO
    for a, kind in alloc.all():
        if kind == "settlement":
            settled += money(a.amount)
        else:
            recovered += money(a.amount)
    adjusted = sum((money(r.recognised_amount) - money(r.remaining_amount) for r in recs), ZERO)
    text = (f"For {scope}: the developer's advances in the books total {_inr(recognised)}. Actual recoveries received from the developer "
            f"{_inr(recovered)}; authorised settlements {_inr(settled)}; so the developer still owes {_inr(outstanding)}.")
    if flat is None:
        unapplied = sum((unapplied_amount(db, rc) for rc in db.query(DeveloperRecovery).filter(
            DeveloperRecovery.society_id == society_id, DeveloperRecovery.kind == "recovery",
            DeveloperRecovery.reversed_at.is_(None)).all()), ZERO)
        if unapplied > 0:
            text += (f" A further {_inr(unapplied)} was received from the developer but is not yet allocated to flats (Unapplied); "
                     "it will reduce the outstanding amount when you allocate it.")
    text += (f"\nBill adjustments ({_inr(adjusted)} used so far) are not part of this: they used the residents' credit and did not bring any "
             "money to the society, so they do not reduce what the developer owes.")
    return LiveAnswer("developer_outstanding", text, [{"recognised": str(recognised), "recovered": str(recovered),
                      "settled": str(settled), "outstanding": str(outstanding)}], explain="settled_but_outstanding")


def _reason_not_adjusted(db: Session, society_id: UUID, flat: Flat, month: Optional[int], year: Optional[int]) -> LiveAnswer:
    label = flat_label(flat)
    bills = (db.query(MaintenanceBill).filter(MaintenanceBill.society_id == society_id, MaintenanceBill.flat_id == flat.id)
             .order_by(MaintenanceBill.bill_date.desc()).all())
    chosen = None
    for b in bills:
        start, _ = bill_period(b)
        if month is None or (start.month == month and (year is None or start.year == year)):
            chosen = b
            break
    when = f" for {date(year or 2000, month, 1):%B}{(' ' + str(year)) if year else ''}" if month else ""
    if chosen is None:
        return LiveAnswer("bill_not_adjusted", f"I found no maintenance bill{when} for {label}, so there was nothing to adjust. "
                          "A bill that has not been generated and issued cannot use an advance.")
    bill = chosen
    start, end = bill_period(bill)
    head = f"{label}, bill {bill.invoice_number} ({start:%d %b %Y} to {end:%d %b %Y}): "
    live = db.query(DeveloperAdvanceAdjustment).filter(DeveloperAdvanceAdjustment.bill_id == bill.id,
                                                       DeveloperAdvanceAdjustment.reversed_at.is_(None)).all()
    if live:
        amt = sum((money(a.amount) for a in live), ZERO)
        return LiveAnswer("bill_not_adjusted", head + f"it was adjusted: {_inr(amt)} was settled against the developer advance. "
                          f"{hc.NOTICE}", [{"bill": str(bill.id), "adjusted": str(amt)}])
    status = getattr(bill.bill_status, "value", str(bill.bill_status))
    reasons = []
    if bill.bill_status not in OPEN_STATUSES:
        reasons.append(f"the bill is {status.lower().replace('_', ' ')}, and only an issued, unpaid bill can use an advance")
    elif money(bill.outstanding) <= 0:
        reasons.append("nothing was outstanding on the bill, and an advance is used only for an amount still due")
    recs = _records(db, society_id, flat.id)
    if not recs:
        reasons.append("the flat has no developer advance on record")
    for r in recs:
        why = None
        if r.status not in ACTIVE_STATUSES:
            why = ("it is fully used" if r.status == "FULLY_ADJUSTED" else
                   f"it is not posted to the books yet (status {r.status.replace('_', ' ').lower()})" if r.status not in ("REVERSED", "REJECTED")
                   else f"it was {r.status.lower()}")
        elif money(r.remaining_amount) <= 0:
            why = "nothing remains of it"
        elif r.needs_owner_review:
            why = "it is on hold because the resident on record changed; an administrator must confirm or reassign it"
        elif not (r.start_period <= start and r.end_period >= end):
            why = f"its period ({_period(r)}) does not cover the whole bill period"
        elif r.resident_id is not None:
            res = db.get(Resident, r.resident_id)
            if res is None or not res.is_active or res.flat_id != r.flat_id:
                why = "the resident on the advance is no longer in the flat"
        if why:
            reasons.append(f"the advance paid on {r.original_payment_date:%d %b %Y} (reference {r.payment_reference or 'none'}) was not used because {why}")
        else:
            reasons.append(f"the advance paid on {r.original_payment_date:%d %b %Y} looks eligible; if the bill is still unpaid, ask an administrator "
                           "to run 'adjust open bills', which settles bills issued before the advance was posted")
    joined = "; ".join(reasons)
    text = head + "not adjusted. " + joined[:1].upper() + joined[1:] + "."
    return LiveAnswer("bill_not_adjusted", text, [{"bill": str(bill.id), "status": status}])


def answer(db: Session, society_id: UUID, question: str, intent: str) -> Optional[LiveAnswer]:
    """Build the answer. Runs read-only; an exception is never turned into a made-up figure."""
    with read_only_session(db):
        flat = find_flat(db, society_id, question)
        if intent == "developer_outstanding":
            return _developer_outstanding(db, society_id, flat)
        if flat is None and intent == "flat_advance":
            return None                                   # no flat named: this is a general question, the manual answers it
        if flat is None:
            return LiveAnswer("need_flat", "Which flat do you mean? Please include the wing and flat number, for example “Flat A-101”, "
                              "so I can read its own records.")
        if intent == "bill_not_adjusted":
            month, year = _month_of(question)
            return _reason_not_adjusted(db, society_id, flat, month, year)
        return _flat_advance(db, society_id, flat)


def explanation(id_: Optional[str]) -> Optional[str]:
    for e in hc.EXPLANATIONS:
        if e["id"] == id_:
            return e["answer"]
    return None
