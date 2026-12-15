"""Audit phase 3 — Engine A checks written from the 2014 model bye-laws, which the society confirmed it has adopted.

Clause numbers are those of the 2014 model PDF (legal/data/model_byelaws_2014.pdf). The audit brief numbers the same clauses one
higher from bye-law 143 on (its 144 = model 143, 145 = 144, 149–150 = 148–149); the society should confirm the offset against its
registered copy. Neither the PDF nor any rule built on it has been verified in the Legal Library, so these findings are only ever
'suspected', never confirmed, and each says which clause it rests on.

- R-PAY-CASH-01  payment above ₹1,500 made out of a cash ledger          (model bye-law 144: crossed a/c payee cheques)
- R-JRN-03       write-off of dues with no General Body / auditor / registrar authority stated   (model bye-laws 148–149)
"""
import re
from decimal import Decimal
from typing import List

from app.modules.accounts_agent.services.context import Ctx, Draft, fmt, money

CASH_PAYMENT_LIMIT = Decimal("1500")                     # model bye-law 144
SOURCE = "2014 model bye-laws (adopted by the society; copy not yet verified in the Legal Library)"
_WRITE_OFF = re.compile(r"write[- ]?off|written off|irrecoverable|bad debt", re.I)
_AUTHORITY = re.compile(r"general body|\bgbm\b|\bagm\b|\bsgm\b|general meeting|auditor|registrar|registering authority|resolution", re.I)


def _live(v) -> bool:
    return not (v.is_cancelled or v.reversal_of_id or v.approval_status == "rejected" or v.voucher_type == "closing")


def check_cash_payment_limit(c: Ctx) -> List[Draft]:
    v = c.voucher
    if v.voucher_type != "payment" or not _live(v):
        return []
    cash = sum((money(e.credit) for e in v.entries
                if money(e.credit) > 0 and c.meta.get(e.account_id, {}).get("is_cash")), Decimal("0"))
    return _cash_draft(c, v, cash)


def _cash_draft(c: Ctx, v, cash: Decimal) -> List[Draft]:
    if cash <= CASH_PAYMENT_LIMIT:
        return []
    return [Draft("R-PAY-CASH-01", "payment_method", "suspected", "MEDIUM", 0.6, "Large payment made in cash",
                  f"{v.voucher_number} pays {fmt(cash)} out of a cash ledger. Bye-law 144 of the {SOURCE} says all payments above "
                  f"{fmt(CASH_PAYMENT_LIMIT)} shall be made by crossed a/c payee cheques.",
                  f"Payments above {fmt(CASH_PAYMENT_LIMIT)} by crossed a/c payee cheque", f"{fmt(cash)} paid in cash",
                  "Confirm how it was paid. If it was a cheque or bank transfer, post it to the bank ledger; if it really was "
                  "cash, record the committee's reason.",
                  {"cash_paid": str(cash), "limit": str(CASH_PAYMENT_LIMIT), "clause": "144 (model, 2014)",
                   "needs_professional_verification": True})]


def check_write_off_authority(c: Ctx) -> List[Draft]:
    v = c.voucher
    if v.voucher_type != "journal" or not c.is_manual or not _live(v):
        return []
    text = f"{v.narration or ''} {v.reference or ''}"
    if not _WRITE_OFF.search(text) or _AUTHORITY.search(text):
        return []
    credited = sum((money(e.credit) for e in v.entries if e.flat_id
                    and c.meta.get(e.account_id, {}).get("system_key") == "members_dues"), Decimal("0"))
    return [Draft("R-JRN-03", "unusual_journal", "suspected", "MEDIUM", 0.55, "Write-off of dues without stated authority",
                  f"{v.voucher_number} is described as a write-off"
                  + (f" ({fmt(credited)} of members' dues)" if credited else "")
                  + f" but names no authority. Bye-laws 148–149 of the {SOURCE} allow dues to be written off only when the "
                    "Statutory Auditor has certified them irrecoverable, the General Body has sanctioned it, and the "
                    "Registering Authority has approved (with the exceptions the bye-law lists).",
                  "Auditor's certificate, General Body sanction and Registering Authority approval on record",
                  "None mentioned", "Add the General Body resolution and the auditor's certificate reference, or reverse the entry.",
                  {"credited": str(credited), "clause": "148–149 (model, 2014)", "needs_professional_verification": True})]


CHECKS = (check_cash_payment_limit, check_write_off_authority)
