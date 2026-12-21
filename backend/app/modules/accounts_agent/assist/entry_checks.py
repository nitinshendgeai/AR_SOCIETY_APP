"""Checks the Accounts Agent runs on a drafted entry BEFORE it is saved for approval. Everything here only reads the
books: it never posts, never creates a ledger and never decides for the person. What it finds is shown on the preview,
kept with the pending voucher, and put in front of the approver.

* possible_duplicates  — a warning with the matching voucher; a legitimate repeat can still be saved.
* gst_review           — GST is flagged for manual review; no rate, split or input-credit eligibility is ever invented.
* ledger history       — what this vendor's, and similar descriptions', APPROVED vouchers were posted to (the existing
                         learning profile: rejected, cancelled or reversed vouchers are never in it).
* build_suggestion     — the recommended ledger with its reason, confidence and alternatives.
* match_vendor         — the vendor a description names (GSTIN, full name, then the words).
* balance              — the debit and credit totals of the proposed lines.
"""
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple
from uuid import UUID

from sqlalchemy.orm import Session, selectinload

from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent.assist import prompt_opt
from app.modules.accounts_agent.models.agent import AgentPattern
from app.modules.accounts_agent.services.learning import NARRATION_PATTERN, Profile


_STOP = {"the", "for", "and", "of", "to", "from", "by", "on", "in", "at", "paid", "received", "bill", "month", "expenses",
         "expense", "charges", "income", "account", "ltd", "pvt", "services", "service", "payment", "through", "via", "with",
         "bank", "cash", "upi", "neft", "rtgs", "imps", "cheque", "ref", "invoice", "inv", "rs", "inr", "amount", "being"}
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def significant_words(text: str) -> List[str]:
    """The words of a description that say what it is about: no filler, numbers or very short words."""
    seen, out = set(), []
    for w in prompt_opt._WORD.findall((text or "").lower()):
        if len(w) > 2 and not w.isdigit() and w not in _STOP and w not in seen and not any(c.isdigit() for c in w):
            seen.add(w)
            out.append(w)
    return out


# ── The double-entry totals ─────────────────────────────────────────────────────────────────────────────────────────

def balance(lines: Sequence[dict]) -> dict:
    """Debit and credit totals of the proposed lines (each line has "debit" and "credit" as Decimals or numeric text)."""
    dr = sum((Decimal(str(l.get("debit") or 0)) for l in lines), Decimal("0"))
    cr = sum((Decimal(str(l.get("credit") or 0)) for l in lines), Decimal("0"))
    return {"debit": f"{dr:.2f}", "credit": f"{cr:.2f}", "balanced": bool(lines) and dr == cr and dr > 0}


# ── Dates written as "20 December" ──────────────────────────────────────────────────────────────────────────────────

_DAY_MONTH = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
                        r"(?:,?\s+(\d{4}))?\b", re.IGNORECASE)
_MONTH_DAY = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
                        r"(?:,?\s+(\d{4}))?\b", re.IGNORECASE)


def date_in_words(text: str, today: date) -> Optional[date]:
    """A day and month written out ("20 December", "Dec 20th 2026"). Without a year, the latest such date that is not in
    the future. None when there is no such date or it is not a real day."""
    m = _DAY_MONTH.search(text or "")
    if m:
        d, mon, y = int(m.group(1)), m.group(2), m.group(3)
    else:
        m = _MONTH_DAY.search(text or "")
        if not m:
            return None
        mon, d, y = m.group(1), int(m.group(2)), m.group(3)
    month = _MONTHS.index(mon.lower()[:3]) + 1
    try:
        if y:
            return date(int(y), month, d)
        found = date(today.year, month, d)
        return found if found <= today else date(today.year - 1, month, d)
    except ValueError:
        return None


# ── Vendor ──────────────────────────────────────────────────────────────────────────────────────────────────────────

GSTIN_RE = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")


def _name_key(s: str) -> str:
    return " ".join(w for w in prompt_opt._WORD.findall((s or "").lower()))


def match_vendor(text: str, vendors: List[dict]) -> Tuple[Optional[str], Optional[str]]:
    """(vendor id, how) for the vendor a description names, or (None, None). Order: a GSTIN in the text that is one vendor's
    own, then the vendor's full name written in the text (the longest name wins), then None — the word-overlap reading
    in the entry flow decides the rest. Never guesses between two vendors."""
    upper = (text or "").upper()
    gst = {g for g in GSTIN_RE.findall(upper)}
    if gst:
        hits = [v for v in vendors if (v.get("gst") or "").strip().upper() in gst]
        if len(hits) == 1:
            return hits[0]["id"], "GSTIN in the description"
    low = f" {_name_key(text)} "
    full = [(len(_name_key(v["name"])), v) for v in vendors if len(_name_key(v["name"])) >= 4 and f" {_name_key(v['name'])} " in low]
    if full:
        full.sort(key=lambda p: -p[0])
        if len(full) == 1 or full[0][0] > full[1][0]:
            return full[0][1]["id"], "vendor name in the description"
    return None, None


# ── What approved vouchers were posted to ───────────────────────────────────────────────────────────────────────────

def vendor_ledger_history(db: Session, society_id: UUID, vendor_id: Optional[UUID]) -> Dict[str, int]:
    """{ledger id: approved payments} for a vendor, from the learning profile (approved vouchers of the last 3 months)."""
    if not vendor_id:
        return {}
    stats = Profile(db, society_id).get("vendor", str(vendor_id))
    return {k: int(n) for k, n in ((stats or {}).get("accounts") or {}).items() if int(n) > 0}


def narration_ledger_history(db: Session, society_id: UUID, text: str, allowed) -> Dict[str, int]:
    """{ledger id: approved vouchers (at most, over the description's words)} for the words of this description, from the learning profile. Only ledgers in
    [allowed] (active, of the right nature) are counted, so an inactive or unsuitable ledger is never recommended."""
    words = significant_words(text)[:12]
    if not words:
        return {}
    rows = (db.query(AgentPattern.stats).filter(AgentPattern.society_id == society_id,
                                                AgentPattern.pattern_type == NARRATION_PATTERN,
                                                AgentPattern.pattern_key.in_(words)).all())
    out: Dict[str, int] = {}
    for (stats,) in rows:
        for lid, n in ((stats or {}).get("accounts") or {}).items():
            if lid in allowed and int(n) > 0:
                out[lid] = max(out.get(lid, 0), int(n))     # a voucher is counted once, not once per word it shares
    return out


def _top(dist: Dict[str, int]) -> Optional[Tuple[str, int, int]]:
    if not dist:
        return None
    lid, n = max(dist.items(), key=lambda kv: kv[1])
    return lid, n, sum(dist.values())


def build_suggestion(*, allowed: Dict[str, str], text: str, vtype: str, vendor_id: Optional[UUID], vendor_hist: Dict[str, int],
                     desc_hist: Dict[str, int], parsed_ledger: Optional[str], read_by: Optional[str],
                     word_ledger: Optional[str], word_key: Optional[str], chosen: Optional[str]) -> dict:
    """The agent's ledger recommendation for an ordinary entry, with its reason, confidence and alternatives.

    The recommendation is computed whether or not the person chose a ledger, so an approver can see both. It is only ever
    one of [allowed] (active ledgers of the right nature in this society). Order of evidence: this vendor's approved
    payments, then what the description says, then similar approved descriptions, then the standard word map."""
    rec: Optional[dict] = None
    top = _top(vendor_hist)
    if top and top[0] in allowed and top[1] / top[2] >= 0.6:
        lid, n, tot = top
        rec = {"ledger_id": lid, "source": "vendor_history",
               "reason": f"{n} of this vendor's {tot} approved payments were posted to {allowed[lid]}.",
               "confidence": "high" if n >= 3 and n / tot >= 0.8 else "medium"}
    if rec is None and parsed_ledger and parsed_ledger in allowed:
        rec = {"ledger_id": parsed_ledger, "source": "description_reading",
               "reason": f"Read from your description by {read_by or 'the app'}.", "confidence": "medium"}
    top = _top(desc_hist)
    if rec is None and top and top[2] >= 2 and top[1] / top[2] >= 0.6:
        lid, n, tot = top
        rec = {"ledger_id": lid, "source": "description_history",
               "reason": f"{n} of {tot} approved entries with similar words were posted to {allowed[lid]}.",
               "confidence": "high" if n >= 4 and n / tot >= 0.8 else "medium"}
    if rec is None and word_ledger and word_ledger in allowed:
        rec = {"ledger_id": word_ledger, "source": "word_map",
               "reason": f"The words of the description point to {allowed[word_ledger]}.",
               "confidence": "low" if word_key == "repairs_general" else "medium"}
    used = chosen or (rec["ledger_id"] if rec else None)
    alts: List[dict] = []

    def add(lid: Optional[str], why: str) -> None:
        if lid and lid in allowed and lid != used and all(a["ledger_id"] != lid for a in alts) and len(alts) < 3:
            alts.append({"ledger_id": lid, "ledger": allowed[lid], "reason": why})
    if rec and chosen and chosen != rec["ledger_id"]:
        add(rec["ledger_id"], "The agent's own recommendation.")
    for lid, n in sorted(vendor_hist.items(), key=lambda kv: -kv[1]):
        add(lid, f"Used for {n} approved payment(s) to this vendor.")
    for lid, n in sorted(desc_hist.items(), key=lambda kv: -kv[1]):
        add(lid, f"Used for {n} approved entr{'y' if n == 1 else 'ies'} with similar words.")
    said = set(prompt_opt._WORD.findall((text or "").lower()))
    pool = [{"id": i, "name": n} for i, n in allowed.items()]
    for x in prompt_opt.rank_names(pool, text, 4):
        if set(prompt_opt._WORD.findall(str(x["name"]).lower())) & said:
            add(x["id"], "The name matches words in your description.")
    out = {"ledger_id": used, "ledger": allowed.get(used) if used else None, "alternatives": alts,
           "agent_recommended": None, "followed_recommendation": None}
    if rec:
        out["agent_recommended"] = {"ledger_id": rec["ledger_id"], "ledger": allowed[rec["ledger_id"]],
                                    "source": rec["source"], "reason": rec["reason"], "confidence": rec["confidence"]}
    if chosen:
        out.update({"source": "user", "reason": "Ledger chosen by you.", "confidence": "high",
                    "followed_recommendation": bool(rec and rec["ledger_id"] == chosen)})
    elif rec:
        out.update({"source": rec["source"], "reason": rec["reason"], "confidence": rec["confidence"]})
    return out


# ── Possible duplicates ─────────────────────────────────────────────────────────────────────────────────────────────

def _similar(a: str, b: str) -> float:
    wa, wb = set(significant_words(a)), set(significant_words(b))
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def possible_duplicates(db: Session, society_id: UUID, *, vtype: str, amount: Decimal, vdate: date,
                        vendor_id: Optional[UUID], reference: Optional[str], money_account_id: UUID,
                        narration: Optional[str], window_days: int, limit: int = 3) -> List[dict]:
    """Live vouchers (pending or approved, not cancelled, reversed or rejected) that look like this entry. A WARNING
    only: nothing is blocked, because a repeat payment of the same amount can be genuine. Two different non-empty
    references, or two different vendors, are evidence of two different transactions and are not listed."""
    window = max(1, int(window_days or 3))
    rows = (db.query(Voucher).options(selectinload(Voucher.entries))
            .filter(Voucher.society_id == society_id, Voucher.is_cancelled == False,  # noqa: E712
                    Voucher.approval_status != "rejected", Voucher.reversal_of_id.is_(None), Voucher.reversed_at.is_(None),
                    Voucher.voucher_type == vtype, Voucher.amount == amount,
                    Voucher.voucher_date >= vdate - timedelta(days=window),
                    Voucher.voucher_date <= vdate + timedelta(days=window))
            .order_by(Voucher.created_at.desc()).limit(50).all())
    mine_ref = (reference or "").strip().lower()
    found = []
    for v in rows:
        o_ref = (v.reference or "").strip().lower()
        if mine_ref and o_ref and mine_ref != o_ref:
            continue
        if vendor_id and v.vendor_id and vendor_id != v.vendor_id:
            continue
        score, why = 0, [f"same amount (₹{v.amount:,.2f})"]
        if mine_ref and mine_ref == o_ref:
            score += 3
            why.append(f"same reference '{v.reference}'")
        if vendor_id and v.vendor_id == vendor_id:
            score += 2
            why.append("same vendor")
        if v.voucher_date == vdate:
            score += 1
            why.append("same date")
        else:
            why.append(f"{abs((v.voucher_date - vdate).days)} day(s) apart")
        if any(e.account_id == money_account_id for e in v.entries):
            score += 1
            why.append("same bank / cash account")
        sim = _similar(narration or "", v.narration or "")
        if sim >= 0.5:
            score += 2 if sim >= 0.8 else 1
            why.append("similar narration")
        if score < 2:
            continue
        found.append((score, v, why))
    found.sort(key=lambda t: -t[0])                        # stable: the newest first among equals
    return [{"voucher_id": str(v.id), "voucher_number": v.voucher_number, "voucher_date": v.voucher_date.isoformat(),
             "amount": f"{v.amount:.2f}", "approval_status": v.approval_status, "reference": v.reference,
             "narration": (v.narration or "")[:120] or None, "level": "likely" if score >= 5 else "possible",
             "reasons": why} for score, v, why in found[:limit]]


# ── GST ─────────────────────────────────────────────────────────────────────────────────────────────────────────────

_GST_WORDS = re.compile(r"\b(gst|cgst|sgst|igst|utgst|itc|input\s+(?:tax\s+)?credit|tax\s+invoice|gstin)\b", re.IGNORECASE)
_GSTIN_FORMAT = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def gst_review(*, text: str, vendor: Optional[dict], vtype: str, skill_key: Optional[str]) -> Optional[dict]:
    """GST on a drafted entry. This voucher form records ONE amount: it has no taxable value, no CGST / SGST / IGST split
    and no input-tax-credit treatment, so none of those is guessed. Three things are reported separately:

    * gst_mentioned   — the description itself says GST (gst, cgst, sgst, igst, itc, input credit, tax invoice, gstin);
    * vendor_has_gstin — the vendor master holds a GSTIN for the vendor (and whether it is a valid GSTIN format);
    * needs_manual_review — a person must check the tax invoice. True when GST is mentioned, when the vendor is
      GST-registered (the payment may include GST that this entry does not show), when the vendor's GSTIN on file is
      malformed, or when a GSTIN in the description is not the vendor's. `review_reasons` says which.

    Returns None when GST is not relevant: a GST / TDS challan entry, or a receipt that does not mention GST (a receipt's
    output GST is not worked out here either). `vendor`: {"name", "gst"} or None."""
    if skill_key in ("gst_deposit", "tds_deposit"):
        return None
    mentioned = bool(_GST_WORDS.search(text or ""))
    if vtype != "payment" and not mentioned:
        return None
    gstin = ((vendor or {}).get("gst") or "").strip().upper() or None
    valid = bool(_GSTIN_FORMAT.match(gstin)) if gstin else None
    in_text = list(dict.fromkeys(GSTIN_RE.findall((text or "").upper())))
    mismatch = bool(gstin and in_text and any(g != gstin for g in in_text))
    reasons: List[str] = []
    flags: List[str] = []
    name = (vendor or {}).get("name") or "the vendor"
    if mentioned:
        reasons.append("gst_mentioned")
        flags.append("The description mentions GST.")
    if vendor and gstin and valid:
        reasons.append("vendor_registered")
        flags.append(f"{name} is GST-registered ({gstin}): the payment may include GST that this entry does not show.")
    if vendor and gstin and not valid:
        reasons.append("vendor_gstin_invalid")
        flags.append(f"The GSTIN on file for {name} ('{gstin}') is not a valid GSTIN format: correct it in the vendor master.")
    if vendor and not gstin and mentioned:
        reasons.append("vendor_gstin_missing")
        flags.append(f"No GSTIN is on file for {name}: ask for the tax invoice and add the GSTIN to the vendor master.")
    if mismatch:
        reasons.append("gstin_mismatch")
        flags.append(f"The GSTIN in the description ({', '.join(in_text)}) is not the one on file for {name}.")
    if not reasons:
        return None
    return {"gst_mentioned": mentioned, "vendor_has_gstin": bool(gstin), "vendor_gstin": gstin, "vendor_gstin_valid": valid,
            "gstin_in_description": in_text, "needs_manual_review": True, "review_reasons": reasons, "flags": flags,
            "message": ("GST is not split in this entry: the full amount is booked as one expense. Check the vendor's tax "
                        "invoice for the taxable value, CGST / SGST / IGST and whether input tax credit may be claimed, and "
                        "have the books treated accordingly before approving. The agent does not assume a rate or eligibility.")}


# ── A bank the description names ("through HDFC Bank") ──────────────────────────────────────────────────────────────

_BANKS = ("hdfc", "icici", "sbi", "kotak", "pnb", "canara", "idbi", "indusind", "bandhan", "saraswat", "cosmos", "baroda",
          "bob", "rbl", "svc", "dcb", "uco", "bom")
_BANK_AFTER = re.compile(r"\b(axis|union|federal|yes|state|central|punjab|karnataka|south indian|city union|equitas|ujjivan|"
                         r"au small finance|jana|csb|tmb|nsdl|dhanlaxmi)\s+bank\b", re.IGNORECASE)
_BANK_ALIASES = {"sbi": "state bank of india", "bob": "bank of baroda", "pnb": "punjab national", "boi": "bank of india"}
_NOT_A_NAME = {"the", "my", "our", "a", "an", "this", "that", "your", "his", "her", "cash", "savings", "saving", "current",
               "paid", "pay", "received", "for", "from", "in", "into", "to", "by", "via", "through", "of", "at", "on", "and",
               "or", "with", "other", "another", "same", "society", "societys", "joint", "main", "new", "old", "co-operative",
               "cooperative", "sbi"}


def named_banks(text: str) -> List[str]:
    """The bank names a description mentions ("HDFC", "Axis Bank", a capitalised "Saraswat Bank"), lower-case, in order.
    Generic words ("the bank", "bank charges", "savings bank") are not names."""
    low = (text or "").lower()
    found: List[str] = []

    def add(n: str) -> None:
        n = n.strip().lower()
        if n and n not in found:
            found.append(n)
    for m in re.finditer(r"\b(" + "|".join(_BANKS) + r")\b", low):
        add(m.group(1))
    for m in _BANK_AFTER.finditer(text or ""):
        add(m.group(1))
    # A capitalised word right before "Bank", not the first word of the description ("Paid Bank charges").
    for m in re.finditer(r"(?<!^)(?<![.!?]\s)\b([A-Z][A-Za-z&.]{2,20})\s+[Bb]ank\b", text or ""):
        if m.start() > 0 and m.group(1).lower() not in _NOT_A_NAME:
            add(m.group(1))
    return found


def _bank_haystack(name: str, bank_name: Optional[str]) -> str:
    return f"{name or ''} {bank_name or ''}".lower()


def banks_matching(token: str, banks: List[dict]) -> List[dict]:
    """The society's bank ledgers ({"id","name","bank_name"}) whose name or bank name carries this bank's name."""
    keys = {token} | ({_BANK_ALIASES[token]} if token in _BANK_ALIASES else set())
    return [b for b in banks if any(re.search(rf"\b{re.escape(k)}", _bank_haystack(b["name"], b.get("bank_name"))) for k in keys)]
