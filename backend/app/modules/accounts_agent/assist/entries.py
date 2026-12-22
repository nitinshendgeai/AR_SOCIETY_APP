"""Accounting entries drafted by the Accounts Agent — for approval, never posted.

The user describes an entry (a sentence, a form, or both). The agent fills in the voucher: the ledger from the user's
own choice, else from what this vendor's payments were posted to in the books (the learned pattern), else from
Claude's reading of the sentence (checked against the society's own ledger list). The voucher is created through the
normal AccountsService with every accounting rule applied, and is ALWAYS saved as pending: it counts in the books only
after someone approves it through the usual voucher approval (whoever drafted it cannot approve it while another
admin or committee member exists).

Proper entries, the way the society's own books are kept (the same as the app's automatic postings):

* a member's maintenance payment is NOT an income receipt — the income was booked when the bill was raised. It is
  recorded against the member's dues (Dr Bank / Cr Members' Dues, the bill marked paid) in Billing, so the agent hands
  it over there instead of drafting a voucher that would count the income twice;
* a payment to a vendor with booked, unpaid bills settles those bills (Dr Sundry Creditors, TDS as booked) in Vendor
  Bills — debiting an expense again would count it twice — so the agent hands that over too;
* a receipt is never credited to a ledger only bills credit (service charges and other recoveries, the funds, interest
  and non-occupancy, Members' Dues);
* everything else (bank interest, hall rent from an outsider, a cash purchase) is drafted here, for approval.

Tokens: the app reads the description itself first (amount, cash or bank, vendor, ledger, date, reference — in English,
Hindi or Marathi words). Claude is asked only when that leaves the amount or the ledger unknown, within the society's
monthly budget, and then gets only the likely ledgers and vendors, not the whole chart.
"""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.modules.accounts.models.accounts import Account, AccountGroup, Voucher
from app.modules.accounts.services.accounts_service import AccountsService
from app.modules.accounts_agent.assist import accounting_skill, claude, entry_checks, prompt_opt, token_guard
from app.modules.accounts_agent.models.agent import AgentEntryDraft
from app.modules.accounts_agent.services import audit
from app.modules.accounts_agent.services.learning import Profile
from app.utils.date_sanity import check_voucher_date
from app.utils.local_time import society_today

MONEY_KEYS = {"bank": "bank", "cash": "cash"}
# Ledgers only maintenance bills credit: a direct receipt into one of these would count member income twice.
from app.modules.accounts.services.chart_of_accounts import ELEMENT_LEDGER as _EL, CHARGE_TYPE_LEDGER as _CTL  # noqa: E402
BILL_ONLY_KEYS = (set(_EL.values()) | set(_CTL.values())
                  | {"members_dues", "interest_on_arrears", "non_occupancy", "fines_penalties", "round_off"}) - {"amenities_income"}
_MEMBER_WORDS = {"maintenance", "dues", "member", "members", "flat", "arrears", "sadasya", "सदस्य",
                 "सभासद", "देखभाल", "मेंटेनन्स", "थकबाकी", "बकाया", "फ्लॅट", "फ्लैट"}


class Redirect(Exception):
    """The entry belongs to another screen, where the app posts it properly; carries what that screen needs."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("message"))
        self.payload = payload


def _flat_in_text(db: Session, society_id: UUID, text: str):
    """The flat the description names ("A-101", "B 304", "flat 1203" when only one wing has it), or None."""
    from app.models.flat import Flat
    from app.models.wing import Wing
    rows = (db.query(Flat, Wing).join(Wing, Wing.id == Flat.wing_id).filter(Wing.society_id == society_id).all())
    # "A-101", "A 101", "A/101", "WING A 101", "B304": a wing name or code right before a flat number.
    pairs = {(w.upper(), n.lstrip("0")) for w, n in
             re.findall(r"(?<![A-Z0-9])([A-Z]{1,8})\s*[-/ ]?\s*(\d{1,5})(?![0-9])",
                        re.sub(r"\bWING\b", " ", (text or "").upper()))}
    hits = []
    for f, w in rows:
        num = (f.flat_number or "").upper().replace(" ", "").lstrip("0")
        names = {(w.name or "").upper().replace("WING", "").strip(), (getattr(w, "code", None) or "").upper()} - {""}
        # A flat number is "101" under wing A ("A-101"), or already carries its wing: "A101".
        if any((wn, num) in pairs or any(wn2 == wn and num == wn + n for wn2, n in pairs) for wn in names):
            hits.append((f, w))
    if len({f.id for f, _ in hits}) == 1:
        return hits[0]
    if not hits:
        bare = [(f, w) for f, w in rows if re.search(rf"\b(?:flat|फ्लॅट|फ्लैट)\s*(?:no\.?\s*)?{re.escape(str(f.flat_number))}\b",
                                                      text or "", re.IGNORECASE)]
        if len({f.id for f, _ in bare}) == 1:
            return bare[0]
    return None


def _open_vendor_bills(db: Session, society_id: UUID, vendor_id: UUID) -> List[dict]:
    from app.modules.vendor.models.vendor import VendorInvoice
    rows = (db.query(VendorInvoice).filter(VendorInvoice.society_id == society_id, VendorInvoice.vendor_id == vendor_id,
                                           VendorInvoice.is_paid == False, VendorInvoice.is_active == True)  # noqa: E712
            .order_by(VendorInvoice.invoice_date).all())
    out = []
    for inv in rows:
        due = (Decimal(str(inv.net_payable_amount if inv.net_payable_amount is not None else inv.total_amount))
               - Decimal(str(inv.paid_amount or 0)))
        if due > 0:
            out.append({"invoice_id": str(inv.id), "invoice_number": inv.invoice_number,
                        "invoice_date": inv.invoice_date.isoformat(), "due": str(due.quantize(Decimal("0.01")))})
    return out
FEATURE = "entry_reading"
AI_LIST_SIZE = 25             # ledgers and vendors sent to Claude: the likeliest ones only

_AMOUNT = re.compile(r"(?<![\w/-])(?:₹|rs\.?|inr|रु\.?|रुपये|रुपए)?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k|thousand|हजार|hazar|"
                     r"lakh|lac|लाख)?(?![\w/-])", re.IGNORECASE)
_DATE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b")
_REF = re.compile(r"\b(?:bill|invoice|inv|cheque|chq|ref|utr|receipt)\s*(?:no\.?|number|#)?\s*[:#-]?\s*"
                  r"([A-Z0-9][A-Z0-9/-]{2,})", re.IGNORECASE)
_FLAT_REF = re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]\s*[-/]\s*\d{1,5}|[A-Za-z]{1,8}\s+wing\s*\d{1,5}|wing\s+[A-Za-z]{1,8}\s*\d{1,5}"
                       r"|(?:flat|फ्लॅट|फ्लैट)\s*(?:no\.?\s*)?\d{1,5})(?![0-9])", re.IGNORECASE)
_RECEIPT_WORDS = {"received", "receive", "receipt", "collected", "credited", "from", "mila", "mile", "jama", "जमा",
                  "मिळाले", "मिला", "प्राप्त", "आले"}
_PAYMENT_WORDS = {"paid", "pay", "payment", "paying", "spent", "to", "diya", "dile", "bhara", "bharle", "bharla",
                  "दिए", "दिले", "दिला", "भरले", "भरला", "भुगतान", "खर्च"}
_CASH_WORDS = {"cash", "nakad", "nagad", "rokh", "रोख", "नकद", "नगद"}
_BANK_WORDS = {"bank", "upi", "neft", "rtgs", "imps", "cheque", "chq", "gpay", "phonepe", "paytm", "बँक", "बैंक"}
_ENTRY_STOP = {"the", "for", "and", "of", "to", "from", "by", "on", "in", "at", "paid", "received", "bill", "month",
               "expenses", "expense", "charges", "income", "account", "a/c", "ltd", "pvt", "services", "service"}


def read_locally(text: str, ledgers: List[dict], vendors: List[dict], today: date) -> dict:
    """What the description says, read by rules (no tokens). Only fields it is sure of are filled."""
    low = (text or "").lower()
    words = set(prompt_opt._WORD.findall(low))
    mapped = set()
    for w in words:
        mapped.update(prompt_opt.lookup(w))
    out: dict = {"unclear": []}
    amounts = []
    plain = _REF.sub(" ", _DATE.sub(" ", text or ""))     # a date or a bill number is not an amount
    plain = _FLAT_REF.sub(" ", plain)                        # nor is a flat ("A-101", "B wing 304", "flat 12")
    plain = entry_checks._MONTH_DAY.sub(" ", entry_checks._DAY_MONTH.sub(" ", plain))   # nor is "20 December" / "Dec 20"
    for m in _AMOUNT.finditer(plain):
        digits = m.group(1).replace(",", "")
        if len(digits) > 10:
            continue
        try:
            v = Decimal(digits)
        except InvalidOperation:
            continue
        unit = (m.group(2) or "").lower()
        v *= 1000 if unit in ("k", "thousand", "हजार", "hazar") else (100000 if unit in ("lakh", "lac", "लाख") else 1)
        if v > 0:
            amounts.append(v)
    if len(set(amounts)) > 1:                            # "for Nov 2026": a year beside the amount is not one
        amounts = [a for a in amounts if not (a == a.to_integral() and 1990 <= a <= 2099)] or amounts
    if len(set(amounts)) == 1:
        out["amount"] = str(amounts[0])
    elif len(set(amounts)) > 1:
        out["unclear"].append("amount (more than one number in the description)")
    if words & _RECEIPT_WORDS and not words & {"paid", "pay", "payment", "diya", "दिए", "दिले", "भुगतान"}:
        out["voucher_type"] = "receipt"
    elif words & _PAYMENT_WORDS or "payment" in mapped:
        out["voucher_type"] = "payment"
    if words & _CASH_WORDS or "cash" in mapped:
        out["money_account"] = "cash"
    elif words & _BANK_WORDS or "bank" in mapped:
        out["money_account"] = "bank"
    if re.search(r"\b(yesterday|kal)\b|काल|कल", low):
        out["voucher_date"] = (today - timedelta(days=1)).isoformat()
    elif (m := _DATE.search(text or "")):
        d, mo, y = (int(x) for x in m.groups())
        y = y + 2000 if y < 100 else y
        try:
            out["voucher_date"] = date(y, mo, d).isoformat()
        except ValueError:
            pass
    elif (written := entry_checks.date_in_words(text or "", today)):
        out["voucher_date"] = written.isoformat()
    if (m := _REF.search(text or "")):
        out["reference"] = m.group(1)[:100]

    def best(items: List[dict]) -> Optional[str]:
        scored = []
        for x in items:
            name = {w for w in prompt_opt._WORD.findall(str(x["name"]).lower()) if w not in _ENTRY_STOP and len(w) > 2}
            hit = len(name & (words | mapped))
            if hit:
                scored.append((hit, x["id"]))
        scored.sort(reverse=True)
        if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
            return scored[0][1]
        return None                                        # nothing, or a tie: not guessed
    named, how = entry_checks.match_vendor(text or "", vendors)       # a GSTIN or the vendor's full name beats word overlap
    out["vendor_id"] = named or best(vendors)
    out["vendor_how"] = how if named else None
    out["ledger_id"] = best(ledgers)
    return out


def _uuid(v) -> Optional[UUID]:
    try:
        return UUID(str(v)) if v else None
    except (ValueError, TypeError):
        return None


def _money(v) -> Optional[Decimal]:
    if v in (None, ""):
        return None
    try:
        d = Decimal(str(v).replace(",", "").replace("₹", "").strip()).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return d if d > 0 else None


def _ledgers(db: Session, society_id: UUID, natures) -> List[dict]:
    """Active ledgers of these natures a drafted entry may use. Income ledgers that only maintenance bills credit (the
    standard recoveries and any ledger an element is set to credit) are left out."""
    from app.modules.billing.models.billing import MaintenanceElement
    rows = (db.query(Account.id, Account.name, Account.system_key, AccountGroup.nature)
            .join(AccountGroup, AccountGroup.id == Account.group_id)
            .filter(Account.society_id == society_id, Account.is_active == True,  # noqa: E712
                    Account.is_cash == False, Account.is_bank == False,  # noqa: E712
                    AccountGroup.nature.in_(natures)).order_by(Account.name).all())
    element_ledgers = {i for (i,) in db.query(MaintenanceElement.credit_ledger_id)
                       .filter(MaintenanceElement.society_id == society_id, MaintenanceElement.credit_ledger_id.isnot(None))}
    return [{"id": str(i), "name": n} for i, n, key, nature in rows
            if not (nature == "income" and (key in BILL_ONLY_KEYS or i in element_ledgers))]


def _vendors(db: Session, society_id: UUID) -> List[dict]:
    from app.modules.vendor.models.vendor import Vendor
    rows = (db.query(Vendor.id, Vendor.company_name, Vendor.gst_number).filter(Vendor.society_id == society_id,
                                                                              Vendor.is_active == True)  # noqa: E712
            .order_by(Vendor.company_name).all())
    return [{"id": str(i), "name": n, "gst": g} for i, n, g in rows]


def _vendor_usual_ledger(db: Session, society_id: UUID, vendor_id: UUID) -> Optional[UUID]:
    stats = Profile(db, society_id).get("vendor", str(vendor_id))
    dist = {k: int(n) for k, n in ((stats or {}).get("accounts") or {}).items() if int(n) > 0}
    if not dist:
        return None
    top, n = max(dist.items(), key=lambda kv: kv[1])
    return _uuid(top) if n / sum(dist.values()) >= 0.6 else None


def _flat_owed(db: Session, society_id: UUID, flat_id: UUID) -> Decimal:
    """What the flat owes on its unpaid bills (0 when none)."""
    from app.modules.billing.models.billing import BillStatus, MaintenanceBill
    rows = db.query(MaintenanceBill.outstanding).filter(
        MaintenanceBill.society_id == society_id, MaintenanceBill.flat_id == flat_id, MaintenanceBill.is_active == True,  # noqa: E712
        MaintenanceBill.bill_status.in_((BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE))).all()
    return sum((Decimal(str(o or 0)) for (o,) in rows), Decimal("0"))


def _vendor_bill_redirect(db: Session, society_id: UUID, vendor_id: UUID, amount: Decimal, text: str, data: dict,
                          parsed) -> None:
    """A payment to a vendor who has booked, unpaid bills settles those bills in Vendor Bills; entering it here would
    count the expense twice. Raises the hand-off, or returns when there is nothing to settle."""
    open_bills = _open_vendor_bills(db, society_id, vendor_id)
    if not open_bills:
        return
    raise Redirect({
        "kind": "vendor_bill_payment", "vendor_id": str(vendor_id), "bills": open_bills, "amount": str(amount),
        "message": (f"This vendor has {len(open_bills)} booked bill(s) not yet paid. Pay them in Vendor Bills: "
                    "the payment settles the bill (Dr Sundry Creditors / Cr Bank, TDS as booked). Debiting the "
                    "expense again here would count it twice. If this payment is for something else, draft it "
                    "with 'not against a bill'."),
        "accounting": "Dr Sundry Creditors (vendor) · Cr Bank / Cash",
        "payment_mode": payment_mode(text, data.get("money_account")),
        "reference": data.get("reference") or (parsed.reference if parsed else None),
        "can_record": amount <= sum((Decimal(b["due"]) for b in open_bills), Decimal("0"))})


def prepare(db: Session, society_id: UUID, data: dict, settings) -> dict:
    """Work out the voucher. Returns the proposal (nothing saved). The accounting skill sorts what kind of entry it is
    first; it may answer with a question (NeedsAnswers) or say the entry belongs elsewhere (Advice)."""
    answers = {str(k): str(v).strip() for k, v in (data.get("answers") or {}).items() if v not in (None, "")}
    data = {**data}
    if answers.get("ledger_id") and not data.get("ledger_id"):
        data["ledger_id"] = answers["ledger_id"]
    svc = AccountsService(db)
    chart = svc.ensure_chart(society_id)
    text = (data.get("text") or "").strip()
    basis: List[str] = []
    unclear: List[str] = []
    parsed = None
    read_by = None
    local: dict = {}
    if text:
        natures = ("expense", "income")
        ledgers, vendors = _ledgers(db, society_id, natures), _vendors(db, society_id)
        today = society_today(db, society_id)
        local = read_locally(text, ledgers, vendors, today)
        has_amount = bool(data.get("amount") or local.get("amount"))
        vendor_for_ledger = _uuid(data.get("vendor_id")) or _uuid(local.get("vendor_id"))
        has_ledger = bool(data.get("ledger_id") or local.get("ledger_id")
                          or (vendor_for_ledger and _vendor_usual_ledger(db, society_id, vendor_for_ledger)))
        if claude.enabled(settings):
            if has_amount and has_ledger:
                token_guard.note(db, society_id, FEATURE, "answered_locally")     # the app could read it: no tokens
            else:
                short_l = prompt_opt.rank_names(ledgers, text, AI_LIST_SIZE)
                short_v = prompt_opt.rank_names(vendors, text, AI_LIST_SIZE)
                estimate = token_guard.estimate_tokens(claude.ENTRY_SYSTEM,
                                                       claude.entry_prompt(text, short_l, short_v, today.isoformat()),
                                                       reply=claude.ENTRY_MAX_TOKENS // 2)
                sent, parsed, why, message = token_guard.reserved_call(
                    db, society_id, settings, FEATURE, estimate,
                    lambda: claude.parse_entry_request(text, short_l, short_v, today.isoformat()), claude.take_usage,
                    submitted_of=claude.was_submitted, hold=estimate + claude.ENTRY_MAX_TOKENS // 2)      # others see the most this request can use
                if sent:
                    if parsed:
                        read_by = "Claude"
                        basis.append("Read from your description by Claude; check every field.")
                        unclear = list(parsed.unclear)
                else:
                    token_guard.note(db, society_id, FEATURE, why)
                    basis.append(message.replace("The clauses are listed without AI wording.",
                                                 "The description was read by the app only.")
                                 .replace("so the clauses are listed without AI wording", "so the description was "
                                          "read by the app only"))
        if parsed is None and any(local.get(k) for k in ("amount", "ledger_id", "vendor_id", "voucher_type")):
            parsed = claude.EntryParse(voucher_type=local.get("voucher_type") or "payment",
                                       amount=local.get("amount"), voucher_date=local.get("voucher_date"),
                                       vendor_id=local.get("vendor_id"), ledger_id=local.get("ledger_id"),
                                       money_account=local.get("money_account") or "bank",
                                       reference=local.get("reference"), narration=text[:250],
                                       unclear=local.get("unclear") or [])
            read_by = "the app"
            basis.append("Read from your description by the app (no AI); check every field.")
            unclear = list(parsed.unclear)
    amount = _money(data.get("amount")) or (_money(parsed.amount) if parsed else None)
    if amount is None:
        raise HTTPException(422, "Give the amount of the entry.")
    vdate = data.get("voucher_date")
    if not vdate and parsed and parsed.voucher_date:
        try:
            vdate = date.fromisoformat(parsed.voucher_date)
        except ValueError:
            vdate = None
    today_ = society_today(db, society_id)
    vdate = vdate or today_
    check_voucher_date(vdate, today_)                           # a typo year is refused at the preview, not only on save
    vendor_list = _vendors(db, society_id)
    vendor_ids = {v["id"] for v in vendor_list}
    if data.get("vendor_id") and str(data["vendor_id"]) not in vendor_ids:
        raise HTTPException(422, "Choose an active vendor of this society.")      # the person's own choice is never dropped silently
    vendor_id = _uuid(data.get("vendor_id")) or (_uuid(parsed.vendor_id) if parsed else None)
    if vendor_id and str(vendor_id) not in vendor_ids:
        vendor_id = None                                         # a vendor the reading made up is dropped
    money_key = data.get("money_account") or (parsed.money_account if parsed else None) or "bank"
    chart, bank_note = _bank_named_in_text(db, society_id, chart, text, answers, money_key)
    if bank_note:
        basis.append(bank_note)
    money_acc = chart.get(MONEY_KEYS.get(money_key, "bank"))
    if money_acc is None or not money_acc.is_active:
        raise HTTPException(422, "The society has no active bank/cash ledger set up.")
    agent_read = _agent_read(parsed, local, read_by)

    # ── The accounting skill: what kind of entry is this? ────────────────────────────────────────────────────────────
    exp_ledgers, inc_ledgers = _ledgers(db, society_id, ("expense",)), _ledgers(db, society_id, ("income",))
    exp_by_id = {x["id"]: x["name"] for x in exp_ledgers}
    ctx = accounting_skill.Ctx(
        text=text, amount=amount, chart=chart, money_key=MONEY_KEYS.get(money_key, "bank"),
        explicit_kind=data.get("voucher_type") if data.get("voucher_type") in ("payment", "receipt") else None,
        treatment=data.get("treatment") or answers.get("treatment"), answers=answers,
        ledger_id=str(data["ledger_id"]) if data.get("ledger_id") else None,
        expense_ids=frozenset(exp_by_id), income_ids=frozenset(x["id"] for x in inc_ledgers), vendor_id=vendor_id,
        parsed_kind=((parsed.voucher_type if read_by == "Claude" else local.get("voucher_type")) if parsed and text else None),
        parsed_ledger_id=(str(parsed.ledger_id) if parsed and parsed.ledger_id else None),
        find_flat=lambda t: _flat_in_text(db, society_id, t) if (t or "").strip() else None,
        flat_owed=lambda fid: _flat_owed(db, society_id, fid),
        expense_choices=lambda: prompt_opt.rank_names(exp_ledgers, text, 10),
        expense_account=lambda lid: (db.get(Account, _uuid(lid)) if str(lid) in exp_by_id else None))
    decision = accounting_skill.decide(ctx)

    if isinstance(decision, accounting_skill.Sorted):
        if decision.vendor_ok and vendor_id and not data.get("not_against_bill"):
            _vendor_bill_redirect(db, society_id, vendor_id, amount, text, data, parsed)
        if vendor_id and decision.kind != "payment":
            vendor_id = None
            basis.append("The vendor was left off: only a payment can be made to a vendor.")
        elines = [{"account_id": l["account"].id, "debit": l["debit"], "credit": l["credit"],
                   **({"flat_id": l["flat_id"]} if l["flat_id"] else {})} for l in decision.lines]
        narration = (data.get("narration") or (parsed.narration if parsed else None) or text or "")[:250] or None
        reference = (data.get("reference") or (parsed.reference if parsed else None) or None)
        shown = [{"account_id": str(l["account"].id), "account": l["account"].name,
                  "debit": f"{l['debit']:.2f}", "credit": f"{l['credit']:.2f}"} for l in decision.lines]
        by = "you" if ctx.treatment else (read_by or "the app")
        suggestion = {"ledger_id": None, "ledger": " · ".join(l["account"].name for l in decision.lines
                                                              if l["account"].id != money_acc.id) or None,
                      "source": "entry_type", "reason": " ".join(decision.reasons) or decision.treatment.summary,
                      "confidence": "high" if ctx.treatment else "medium", "alternatives": [], "agent_recommended": None,
                      "followed_recommendation": None, "entry_type": decision.treatment.name}
        return _finish(db, society_id, settings, data, {
            "voucher_type": decision.kind, "voucher_date": vdate, "amount": amount, "vendor_id": vendor_id,
            "narration": narration, "reference": reference, "entries": elines, "unclear": unclear,
            "basis": basis, "skill": decision.info(), "lines": shown, "ledger_suggestion": suggestion},
            money_acc=money_acc, text=text, agent_read=agent_read, read_by=read_by, vendor_list=vendor_list,
            names={x["id"]: x["name"] for x in ledgers_all(exp_ledgers, inc_ledgers)}, agent_ledger_id=None,
            skill_key=decision.treatment.key, interpreted_by=by)

    vtype = decision.kind
    skill_info = {"key": decision.treatment, "name": accounting_skill.TREATMENTS[decision.treatment].name, "kind": vtype,
                  "summary": accounting_skill.TREATMENTS[decision.treatment].summary, "reasons": decision.reasons,
                  "cautions": [], "accounting": None, "alternatives": []}
    if vendor_id and vtype != "payment":
        raise HTTPException(422, "Only a payment can be made to a vendor.")
    if vtype == "receipt" and not data.get("ledger_id"):
        hit = _flat_in_text(db, society_id, text)
        words = set(prompt_opt._WORD.findall(text.lower()))
        if hit is not None or words & _MEMBER_WORDS or _FLAT_REF.search(text):
            f, w = hit if hit is not None else (None, None)
            label = f"{w.name} {f.flat_number}" if f is not None else None
            raise Redirect({
                "kind": "member_receipt", "flat_id": str(f.id) if f is not None else None, "flat": label,
                "amount": str(amount), "money_account": data.get("money_account") or (parsed.money_account if parsed else "bank"),
                "message": (f"This is a member's payment{' from ' + label if label else ''}. Record it in Billing → Online "
                            "payments → Record payment: the app issues the receipt, credits the member's dues and marks "
                            "the bill paid (Dr Bank / Cr Members' Dues). A voucher here would book the income a second "
                            "time, because it was booked when the bill was raised."),
                "accounting": "Dr Bank / Cash · Cr Members' Dues (that flat)",
                "payment_mode": payment_mode(text, data.get("money_account")),
                "reference": data.get("reference") or (parsed.reference if parsed else None),
                "can_record": f is not None})
    if vtype == "payment" and vendor_id and not data.get("not_against_bill"):
        _vendor_bill_redirect(db, society_id, vendor_id, amount, text, data, parsed)

    allowed = exp_by_id if vtype == "payment" else {x["id"]: x["name"] for x in inc_ledgers}
    ledger_id = _uuid(data.get("ledger_id"))
    if ledger_id and str(ledger_id) not in allowed:
        raise HTTPException(422, "Choose an active expense (payment) or income (receipt) ledger of this society.")
    word_key = accounting_skill.ledger_key_from_words(text, vtype)
    word_ledger = str(chart[word_key].id) if word_key and chart.get(word_key) is not None else None
    sugg = entry_checks.build_suggestion(
        allowed=allowed, text=text, vtype=vtype, vendor_id=vendor_id,
        vendor_hist=entry_checks.vendor_ledger_history(db, society_id, vendor_id),
        desc_hist=entry_checks.narration_ledger_history(db, society_id, text, allowed) if text else {},
        parsed_ledger=str(_uuid(parsed.ledger_id)) if parsed and _uuid(parsed.ledger_id) else None, read_by=read_by,
        word_ledger=word_ledger, word_key=word_key, chosen=str(ledger_id) if ledger_id else None)
    agent_ledger_id = (sugg["agent_recommended"] or {}).get("ledger_id")
    if ledger_id:
        basis.append("Ledger chosen by you.")
    elif sugg["ledger_id"]:
        ledger_id = _uuid(sugg["ledger_id"])
        basis.append({
            "vendor_history": "Ledger: where this vendor's payments were posted in the last three months.",
            "description_reading": f"Ledger read from your description by {read_by or 'the app'}.",
            "description_history": "Ledger: where similar approved entries were posted in the last three months.",
            "word_map": f"Ledger sorted from your description: {allowed[sugg['ledger_id']]}.",
        }[sugg["source"]])
    if not ledger_id:
        pool = [{"id": i, "name": n} for i, n in allowed.items()]
        raise accounting_skill.NeedsAnswers({
            "message": "The agent could not tell which ledger this belongs to.",
            "treatment": {"key": decision.treatment, "name": skill_info["name"]},
            "questions": [accounting_skill._choice(
                "ledger_id", "Which ledger should this be " + ("charged to?" if vtype == "payment" else "credited to?"),
                [(x["id"], x["name"]) for x in prompt_opt.rank_names(pool, text, 10)])]})

    narration = (data.get("narration") or (parsed.narration if parsed else None) or text or "")[:250] or None
    reference = (data.get("reference") or (parsed.reference if parsed else None) or None)
    if vtype == "payment":
        entries = [{"account_id": ledger_id, "debit": amount, "credit": Decimal("0")},
                   {"account_id": money_acc.id, "debit": Decimal("0"), "credit": amount}]
    else:
        entries = [{"account_id": money_acc.id, "debit": amount, "credit": Decimal("0")},
                   {"account_id": ledger_id, "debit": Decimal("0"), "credit": amount}]
    names = {**allowed, str(money_acc.id): money_acc.name}
    return _finish(db, society_id, settings, data, {
        "voucher_type": vtype, "voucher_date": vdate, "amount": amount, "vendor_id": vendor_id,
        "narration": narration, "reference": reference, "entries": entries, "basis": basis, "unclear": unclear,
        "skill": {**skill_info, "accounting": ("Dr " + allowed[str(ledger_id)] + " · Cr " + money_acc.name) if vtype == "payment"
                  else ("Dr " + money_acc.name + " · Cr " + allowed[str(ledger_id)]),
                  "alternatives": [{"key": k, "name": accounting_skill.TREATMENTS[k].name}
                                   for k, _ in accounting_skill.candidates(text, (vtype,))[:4]]},
        "lines": [{"account_id": str(e["account_id"]), "account": names.get(str(e["account_id"])),
                   "debit": f"{e['debit']:.2f}", "credit": f"{e['credit']:.2f}"} for e in entries],
        "ledger_suggestion": sugg},
        money_acc=money_acc, text=text, agent_read=agent_read, read_by=read_by, vendor_list=vendor_list, names=allowed,
        agent_ledger_id=agent_ledger_id, skill_key=skill_info["key"], interpreted_by=read_by or "the app")


_BANK_MOVES = re.compile(r"\b(withdr\w+|deposit\w*|transfer\w*)\b", re.IGNORECASE)


def _bank_named_in_text(db: Session, society_id: UUID, chart: dict, text: str, answers: dict, money_key: str):
    """A bank the description names must be one of the society's own bank ledgers; the default bank is never used in its
    place without saying so. Returns (the chart with "bank" pointing at the right ledger, a note for the basis).

    * the person answered "which bank account": that one (it must be an active bank ledger of this society);
    * one bank named and exactly one bank ledger carries that name: that ledger, and the basis says so;
    * a bank named that no bank ledger carries (or several do): the agent ASKS, listing the society's bank ledgers; it never
      creates a ledger and never falls back to the default;
    * no bank named: the chart's own bank ledger, as before."""
    rows = (db.query(Account.id, Account.name, Account.bank_name)
            .filter(Account.society_id == society_id, Account.is_active == True, Account.is_bank == True)  # noqa: E712
            .order_by(Account.name).all())
    banks = [{"id": str(i), "name": n, "bank_name": b} for i, n, b in rows]
    chosen = (answers or {}).get("bank_account_id")
    if chosen:
        hit = next((b for b in banks if b["id"] == str(chosen)), None)
        if hit is None:
            raise HTTPException(422, "Choose an active bank ledger of this society.")
        return {**chart, "bank": db.get(Account, UUID(hit["id"]))}, f"Bank: {hit['name']} (chosen by you)."
    names = entry_checks.named_banks(text)
    if not names or not (money_key == "bank" or _BANK_MOVES.search(text or "")):
        return chart, None
    matched = {b["id"]: b for n in names for b in entry_checks.banks_matching(n, banks)}
    if len(names) == 1 and len(matched) == 1:
        hit = next(iter(matched.values()))
        return {**chart, "bank": db.get(Account, UUID(hit["id"]))}, f"Bank: {hit['name']} (named in your description)."
    shown = ", ".join(n.upper() if len(n) <= 5 else n.title() for n in names)
    why = (f"Your description names {shown}, but several of the society's bank ledgers fit that." if len(matched) > 1 else
           f"Your description names {shown}, but the society has no bank ledger of that name (the agent does not create "
           "ledgers: add it in Chart of Accounts first, or pick the account actually used).")
    raise accounting_skill.NeedsAnswers({
        "message": why, "treatment": None,
        "questions": [accounting_skill._choice("bank_account_id", "Which bank account was used?",
                                               [(b["id"], b["name"]) for b in (list(matched.values()) or banks)])]})


def ledgers_all(*groups) -> List[dict]:
    return [x for g in groups for x in g]


def _agent_read(parsed, local: dict, read_by: Optional[str]) -> dict:
    """What the agent itself read from the description (before anything the person typed overrides it), field → value.
    Only fields it actually found: the app's reading fills nothing it is unsure of; Claude's default (bank) is not a finding
    unless the person's description said so."""
    out: dict = {}
    if parsed is None:
        return out
    src = ({"amount": parsed.amount, "voucher_type": parsed.voucher_type, "voucher_date": parsed.voucher_date,
            "vendor_id": parsed.vendor_id, "ledger_id": parsed.ledger_id, "money_account": parsed.money_account,
            "reference": parsed.reference} if read_by == "Claude" else
           {k: local.get(k) for k in ("amount", "voucher_type", "voucher_date", "vendor_id", "ledger_id", "money_account",
                                      "reference")})
    for k, v in src.items():
        if v not in (None, ""):
            out[k] = str(v)
    return out


def _finish(db: Session, society_id: UUID, settings, data: dict, p: dict, *, money_acc, text: str, agent_read: dict,
            read_by: Optional[str], vendor_list: List[dict], names: dict, agent_ledger_id: Optional[str],
            skill_key: Optional[str], interpreted_by: str) -> dict:
    """The checks every drafted entry passes before it can be previewed or saved: balanced, duplicate warning, GST review,
    and what the agent read / what the person changed. A voucher that does not balance is refused here."""
    bal = entry_checks.balance(p["entries"])
    if not bal["balanced"]:
        raise HTTPException(422, f"The entry does not balance (debit ₹{bal['debit']}, credit ₹{bal['credit']}): it cannot be "
                                 "saved for approval.")
    dups = entry_checks.possible_duplicates(
        db, society_id, vtype=p["voucher_type"], amount=p["amount"], vdate=p["voucher_date"], vendor_id=p["vendor_id"],
        reference=p["reference"], money_account_id=money_acc.id, narration=p["narration"],
        window_days=getattr(settings, "duplicate_window_days", 3))
    vendor = next((v for v in vendor_list if p["vendor_id"] and v["id"] == str(p["vendor_id"])), None)
    gst = entry_checks.gst_review(text=text, vendor=vendor, vtype=p["voucher_type"], skill_key=skill_key)
    vname = {v["id"]: v["name"] for v in vendor_list}
    read: dict = {}
    for k, v in agent_read.items():
        if k == "vendor_id" and v in vname:
            read["vendor"] = {"id": v, "name": vname[v]}
        elif k == "ledger_id" and v in names:
            read["ledger"] = {"id": v, "name": names[v]}
        elif k not in ("vendor_id", "ledger_id"):
            read[k] = v
    edits = _edits(data, agent_read, agent_ledger_id, p, names, vname)
    p.update({"read": {"by": read_by, "fields": read} if read else None, "duplicates": dups, "gst": gst, "balance": bal,
              "edits": edits, "interpreted_by": interpreted_by, "original_text": text or None})
    return p


def _edits(data: dict, agent_read: dict, agent_ledger_id: Optional[str], p: dict, names: dict, vname: dict) -> List[dict]:
    """The fields the person set to something other than what the agent read: shown to the approver, never an error."""
    out: List[dict] = []

    def add(field, agent, you):
        if agent is not None and you is not None and str(agent) != str(you):
            out.append({"field": field, "agent": str(agent), "you": str(you)})
    if data.get("amount") and agent_read.get("amount"):
        a, y = _money(agent_read["amount"]), _money(data["amount"])
        if a is not None and y is not None and a != y:
            add("amount", f"₹{a:,.2f}", f"₹{y:,.2f}")
    if data.get("voucher_date") and agent_read.get("voucher_date"):
        add("date", agent_read["voucher_date"], str(data["voucher_date"]))
    if data.get("voucher_type") and agent_read.get("voucher_type"):
        add("type", agent_read["voucher_type"], data["voucher_type"])
    if data.get("money_account") and agent_read.get("money_account"):
        add("bank / cash", agent_read["money_account"], data["money_account"])
    if data.get("reference") and agent_read.get("reference"):
        add("reference", agent_read["reference"], data["reference"])
    if data.get("vendor_id") and agent_read.get("vendor_id"):
        add("vendor", vname.get(agent_read["vendor_id"], agent_read["vendor_id"]),
            vname.get(str(data["vendor_id"]), str(data["vendor_id"])))
    if data.get("ledger_id") and agent_ledger_id:
        add("ledger", names.get(agent_ledger_id, agent_ledger_id), names.get(str(data["ledger_id"]), str(data["ledger_id"])))
    return out


def draft(db: Session, society_id: UUID, user, data: dict, settings, save: bool) -> dict:
    try:
        p = prepare(db, society_id, data, settings)
    except Redirect as r:
        db.commit()                                        # keep the usage counters of any reading done
        return {"redirect": r.payload, "saved": False, "lines": [], "basis": [], "unclear": []}
    except accounting_skill.NeedsAnswers as q:
        db.commit()
        return {"questions": q.payload, "saved": False, "lines": [], "basis": [], "unclear": []}
    except accounting_skill.Advice as a:
        db.commit()
        return {"advice": a.payload, "saved": False, "lines": [], "basis": [], "unclear": []}
    out = {k: (str(v) if isinstance(v, (Decimal, UUID, date)) else v) for k, v in p.items() if k != "entries"}
    out["saved"] = False
    if not save:
        return out
    svc = AccountsService(db)
    _serialize_saves(db, society_id)                          # one agent save at a time per society (see below)
    again = _same_draft_just_saved(db, society_id, user, p)
    if again is not None:                                    # a double tap / retry: the first voucher stands, no second one
        _store_record(db, society_id, user, again, p)        # a retry after a failure completes what the failure left out
        db.commit()
        out.update({"saved": True, "voucher_id": str(again.id), "voucher_number": again.voucher_number,
                    "approval_status": again.approval_status, "already_saved": True})
        return out
    v = svc.create_manual_voucher({
        "society_id": society_id, "voucher_type": p["voucher_type"], "voucher_date": p["voucher_date"],
        "narration": p["narration"], "reference": p["reference"], "vendor_id": p["vendor_id"],
        "entries": p["entries"]}, user, keep_pending=True,
        approval_note="Drafted by the Accounts Agent: check it, then another admin or committee member approves it.")
    _store_record(db, society_id, user, v, p)
    db.commit()
    out.update({"saved": True, "voucher_id": str(v.id), "voucher_number": v.voucher_number,
                "approval_status": v.approval_status})
    return out


def _serialize_saves(db: Session, society_id: UUID) -> None:
    """On PostgreSQL, take a transaction-level advisory lock for this society, held until the voucher is committed, so
    two Saves at the same moment run one after the other: the second then sees the first's voucher (and returns it when it
    is the same entry) instead of racing it, and the two can never be handed the same voucher number. Other databases
    (the SQLite used in tests) are single-writer already."""
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy import text
        key = (society_id.int ^ 0x5EA5ED17F0A1C0DE) & 0x7FFFFFFFFFFFFFFF            # a signed 63-bit key for this society
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})


def _store_record(db: Session, society_id: UUID, user, v: Voucher, p: dict) -> None:
    """What the agent worked out for this voucher, kept for the approver, plus the audit line. Idempotent: a voucher that
    already has its record (a retry) gets neither again. Information only: approving never reads it."""
    if db.query(AgentEntryDraft.id).filter(AgentEntryDraft.voucher_id == v.id).first() is not None:
        return
    db.add(AgentEntryDraft(
        society_id=society_id, voucher_id=v.id, created_by=user.id, original_text=p.get("original_text"),
        reading=p.get("read"), read_by=((p.get("read") or {}).get("by") or p.get("interpreted_by")),
        suggestion=p.get("ledger_suggestion"), skill=p.get("skill"),
        warnings={"duplicates": p.get("duplicates") or [], "gst": p.get("gst")},
        edits=p.get("edits") or [], lines=p.get("lines"), balance=p.get("balance")))
    audit.record(db, society_id, "entry_drafted", "voucher", v.id, user.id,
                 {"voucher": v.voucher_number, "amount": str(v.amount), "basis": p["basis"],
                  "entry_type": (p.get("skill") or {}).get("key"),
                  "duplicate_warnings": [d["voucher_number"] for d in p.get("duplicates") or []],
                  "gst_review": bool(p.get("gst")), "changed_by_preparer": [e["field"] for e in p.get("edits") or []]})


DOUBLE_SAVE_SECONDS = 120


def _same_draft_just_saved(db: Session, society_id: UUID, user, p: dict) -> Optional[Voucher]:
    """The pending voucher this same person saved moments ago with exactly the same type, date, amount, reference,
    narration and lines — i.e. the same Save sent twice. A different entry that merely looks similar is not this."""
    from sqlalchemy.orm import selectinload
    rows = (db.query(Voucher).options(selectinload(Voucher.entries))
            .filter(Voucher.society_id == society_id, Voucher.created_by == user.id, Voucher.approval_status == "pending",
                    Voucher.is_cancelled == False, Voucher.voucher_type == p["voucher_type"],  # noqa: E712
                    Voucher.voucher_date == p["voucher_date"], Voucher.amount == p["amount"],
                    Voucher.created_at >= datetime.utcnow() - timedelta(seconds=DOUBLE_SAVE_SECONDS)).all())
    want = sorted((str(e["account_id"]), Decimal(str(e["debit"])), Decimal(str(e["credit"]))) for e in p["entries"])
    for v in rows:
        if (v.reference or None) == (p["reference"] or None) and (v.narration or None) == (p["narration"] or None) \
                and sorted((str(e.account_id), Decimal(str(e.debit)), Decimal(str(e.credit))) for e in v.entries) == want:
            return v
    return None


def draft_record(db: Session, society_id: UUID, voucher_id: UUID) -> Optional[dict]:
    """What the agent read, recommended and warned about for a voucher it drafted, for the approver. None when the voucher
    was not drafted by the agent. Read-only."""
    row = (db.query(AgentEntryDraft).filter(AgentEntryDraft.voucher_id == voucher_id,
                                            AgentEntryDraft.society_id == society_id).first())
    if row is None:
        return None
    w = row.warnings or {}
    return {"voucher_id": str(row.voucher_id), "original_text": row.original_text, "read_by": row.read_by,
            "reading": row.reading, "ledger_suggestion": row.suggestion, "skill": row.skill,
            "duplicates": w.get("duplicates") or [], "gst": w.get("gst"), "changed_by_preparer": row.edits or [],
            "lines": row.lines or [], "balance": row.balance}


# ── "Record it for me": the agent records the hand-off itself, through the proper flow ────────────────────────────

_MODE_WORDS = [("cheque", "cheque"), ("chq", "cheque"), ("neft", "neft"), ("rtgs", "rtgs"), ("imps", "bank_transfer"),
               ("upi", "upi"), ("gpay", "upi"), ("phonepe", "upi"), ("paytm", "upi"), ("transfer", "bank_transfer"),
               ("cash", "cash"), ("rokh", "cash"), ("nakad", "cash"), ("रोख", "cash"), ("नकद", "cash")]


def payment_mode(text: str, money_account: Optional[str]) -> str:
    low = (text or "").lower()
    for word, mode in _MODE_WORDS:
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", low):
            return mode
    return "cash" if money_account == "cash" else "bank_transfer"


def record(db: Session, society_id: UUID, user, data: dict) -> dict:
    """Record a member's payment or a vendor-bill payment the agent handed off, after the person confirmed it — with
    the same service and controls as the office screens (receipt issued, dues and bills updated, posted to the books;
    non-cash member payments wait for bank reconciliation as usual)."""
    from app.modules.billing.models.billing import PaymentMode
    from app.modules.billing.services.billing_service import BillingService
    from app.modules.vendor.models.vendor import VendorPaymentMode
    from app.modules.vendor.services.vendor_service import VendorService_
    if not data.get("confirm"):
        raise HTTPException(422, "Confirm the entry before the agent records it.")
    amount = _money(data.get("amount"))
    if amount is None:
        raise HTTPException(422, "Give the amount.")
    on = data.get("paid_on") or society_today(db, society_id)
    text = (data.get("text") or "").strip()
    mode = data.get("payment_mode") or payment_mode(text, data.get("money_account"))
    ref = (data.get("reference") or "").strip() or None
    kind = data.get("kind")

    if kind == "member_receipt":
        flat_id = _uuid(data.get("flat_id"))
        if flat_id is None:
            raise HTTPException(422, "Choose the member's flat.")
        if mode != "cash" and mode != "cheque" and not ref:
            raise HTTPException(422, "Give the UPI / bank transaction reference (UTR), or record it in Billing with "
                                     "the payment screenshot.")
        sub = BillingService(db).create_online_payment_submission(
            flat_id=flat_id, amount=amount, payment_date=on, payment_mode=PaymentMode(mode), transaction_ref=ref,
            bank_name=None, notes=("Recorded by the Accounts Agent" + (f": {text[:200]}" if text else "")), user=user,
            require_screenshot=False)
        settled = [a.bill.invoice_number for a in getattr(sub, "allocations", []) or [] if a.bill is not None]
        audit.record(db, society_id, "entry_recorded", "online_payment", sub.id, user.id,
                     {"kind": kind, "amount": str(amount), "receipt": sub.receipt_number, "bills": settled})
        db.commit()
        status = getattr(sub.status, "value", str(sub.status))
        return {"kind": kind, "recorded": True, "reference": sub.receipt_number, "amount": str(amount),
                "settled": settled, "status": status,
                "summary": (f"Receipt {sub.receipt_number} issued for {flat_label_of(db, flat_id)}: Dr "
                            f"{'Cash' if mode == 'cash' else 'Bank'} / Cr Members' Dues"
                            + (f", set off against {', '.join(settled)}" if settled else ", kept as an advance")
                            + ("." if status == "reconciled" else "; it waits for bank reconciliation as usual."))}

    if kind == "vendor_bill_payment":
        vendor_id = _uuid(data.get("vendor_id"))
        if vendor_id is None:
            raise HTTPException(422, "Choose the vendor.")
        remaining, items = amount, []
        for b in _open_vendor_bills(db, society_id, vendor_id):          # oldest first
            if remaining <= 0:
                break
            pay = min(remaining, Decimal(b["due"]))
            items.append({"invoice_id": UUID(b["invoice_id"]), "amount": pay, "number": b["invoice_number"]})
            remaining -= pay
        if not items:
            raise HTTPException(422, "This vendor has no unpaid booked bills; draft the payment as a voucher instead.")
        if remaining > 0:
            raise HTTPException(422, f"The amount is ₹{remaining} more than the vendor's unpaid bills; pay the bills "
                                     "and draft the rest (an advance) as a voucher.")
        out = VendorService_(db).pay_bills(
            vendor_id, [{"invoice_id": i["invoice_id"], "amount": i["amount"]} for i in items], on,
            VendorPaymentMode(mode), ref, None, user, None)
        audit.record(db, society_id, "entry_recorded", "vendor_payment", vendor_id, user.id,
                     {"kind": kind, "amount": str(amount), "bills": [i["number"] for i in items]})
        db.commit()
        return {"kind": kind, "recorded": True, "amount": str(amount), "settled": [i["number"] for i in items],
                "status": "paid", "result": out if isinstance(out, dict) else None,
                "summary": (f"Paid {', '.join(i['number'] for i in items)}: Dr Sundry Creditors / Cr "
                            f"{'Cash' if mode == 'cash' else 'Bank'}, TDS as booked on each bill.")}
    raise HTTPException(422, "Unknown entry kind.")


def flat_label_of(db: Session, flat_id: UUID) -> str:
    from app.models.flat import Flat
    from app.models.wing import Wing
    row = db.query(Flat, Wing).join(Wing, Wing.id == Flat.wing_id).filter(Flat.id == flat_id).first()
    return f"{row[1].name} {row[0].flat_number}" if row else "the flat"
