"""Audit phase 2 — detection gaps that need no bye-law text. Read-only; none of these is ever a confirmed finding.

- R-RCP-DUP-05  two manual receipts for the same flat and amount within a few days, with different references (AA-06)
- R-SUP-01      a manual receipt or payment above SUPPORT_THRESHOLD with no reference, no document and no narration (AA-07)
- R-JRN-02      a manual journal that credits a flat's Members' Dues with no reference or stated authority (AA-05)
"""
import re
from datetime import timedelta
from decimal import Decimal
from typing import List

from app.modules.accounts.models.accounts import Voucher, VoucherDocument
from app.modules.accounts_agent.services.context import Ctx, Draft, fmt, money

SUPPORT_THRESHOLD = Decimal("10000")       # a fixed informational floor; not a bye-law figure
RECEIPT_WINDOW_DAYS = 3
_AUTHORITY = re.compile(r"resolution|approved|committee|sgm|agm|board|authori[sz]|waive[dr]? by|as per", re.I)


def _live(v: Voucher) -> bool:
    return not (v.is_cancelled or v.reversal_of_id or v.approval_status == "rejected" or v.voucher_type == "closing")


def _order(v: Voucher) -> tuple:
    from datetime import datetime
    return (v.created_at or datetime.min, v.voucher_number or "", str(v.id))


def _flat_of(v: Voucher):
    return next((e.flat_id for e in v.entries if e.flat_id), None)


def check_duplicate_manual_receipts(c: Ctx) -> List[Draft]:
    """Two genuine payments can look alike, so this is only ever 'suspected', at low confidence. A repeat with the SAME
    reference is already caught by R-DUP-02/03; this covers the pair that differ only in their references."""
    v = c.voucher
    flat = _flat_of(v)
    if v.voucher_type != "receipt" or not c.is_manual or not _live(v) or flat is None:
        return []
    mine = (v.reference or "").strip().lower()
    out: List[Draft] = []
    cands = (c.db.query(Voucher).filter(
        Voucher.society_id == v.society_id, Voucher.id != v.id, Voucher.voucher_type == "receipt",
        Voucher.source_type.is_(None), Voucher.is_cancelled == False, Voucher.reversal_of_id.is_(None),  # noqa: E712
        Voucher.approval_status != "rejected", Voucher.amount == v.amount,
        Voucher.voucher_date >= v.voucher_date - timedelta(days=RECEIPT_WINDOW_DAYS),
        Voucher.voucher_date <= v.voucher_date + timedelta(days=RECEIPT_WINDOW_DAYS))
        .order_by(Voucher.created_at).limit(25).all())
    for o in cands:
        if _order(o) > _order(v) or _flat_of(o) != flat:
            continue                                   # only the later receipt of the pair is flagged
        theirs = (o.reference or "").strip().lower()
        if mine and theirs and mine == theirs:
            continue                                   # same reference: the duplicate rules already own this pair
        pair = ":".join(sorted([str(v.id), str(o.id)]))
        out.append(Draft("R-RCP-DUP-05", "duplicate", "suspected", "LOW", 0.45, "Possible repeated member receipt",
                         f"{v.voucher_number} and {o.voucher_number} are manual receipts for the same flat and the same amount "
                         f"({fmt(v.amount)}) within {RECEIPT_WINDOW_DAYS} days, with different references "
                         f"({v.reference or 'none'} / {o.reference or 'none'}). They may be two genuine payments.",
                         "Each receipt matches a different payment", "Same flat and amount, days apart",
                         "Check the bank statement: if one payment was entered twice, cancel the later receipt.",
                         {"other_voucher": o.voucher_number, "other_voucher_id": str(o.id), "amount": str(money(v.amount)),
                          "references": [v.reference or None, o.reference or None]}, subject=pair))
    return out


def check_missing_support(c: Ctx) -> List[Draft]:
    v = c.voucher
    if v.voucher_type not in ("receipt", "payment") or not c.is_manual or not _live(v) or money(v.amount) < SUPPORT_THRESHOLD:
        return []
    if (v.reference or "").strip() or (v.narration or "").strip():
        return []
    has_doc = c.db.query(VoucherDocument.id).filter(VoucherDocument.voucher_id == v.id).first() is not None
    if has_doc:
        return []
    return [Draft("R-SUP-01", "missing_support", "informational", "LOW", 0.6, "Large manual entry with no supporting detail",
                  f"{v.voucher_number} ({fmt(v.amount)}) is a manual {v.voucher_type} with no reference, no narration and no "
                  "attached document, so nothing records what it was for.",
                  "A reference, a narration or an attached document", "None of the three",
                  "Add the cheque/UTR/bill number or attach the supporting document.",
                  {"amount": str(money(v.amount)), "threshold": str(SUPPORT_THRESHOLD)})]


def check_dues_journal_authority(c: Ctx) -> List[Draft]:
    v = c.voucher
    if v.voucher_type != "journal" or not c.is_manual or not _live(v):
        return []
    credited = [e for e in v.entries if money(e.credit) > 0 and e.flat_id
                and c.meta.get(e.account_id, {}).get("system_key") == "members_dues"]
    if not credited:
        return []
    text = f"{v.reference or ''} {v.narration or ''}"
    if (v.reference or "").strip() or _AUTHORITY.search(text):
        return []
    total = sum((money(e.credit) for e in credited), Decimal("0"))
    return [Draft("R-JRN-02", "unusual_journal", "suspected", "MEDIUM", 0.5, "Dues reduced by journal with no stated authority",
                  f"{v.voucher_number} credits {fmt(total)} to members' dues without a reference or any mention of an "
                  "approving resolution. A waiver or write-off of dues needs the committee's authority on record.",
                  "A reference or the authority (resolution) for the write-off", "No reference or authority stated",
                  "Add the resolution or approval reference to the voucher, or reverse the journal if it was not authorised.",
                  {"credited": str(total), "flats": sorted({str(e.flat_id) for e in credited})})]


CHECKS = (check_duplicate_manual_receipts, check_missing_support, check_dues_journal_authority)
