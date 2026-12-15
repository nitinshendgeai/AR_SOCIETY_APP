"""Audit phase 2 — scan checks that need no bye-law text (read-only, never confirmed)."""
from decimal import Decimal
from typing import List

from app.modules.accounts.models.accounts import Account


def _money(x) -> Decimal:
    return Decimal(str(x or 0)).quantize(Decimal("0.01"))


def chk_opening_balances(s) -> List:
    """A-OPN-01: the opening balances of all ledgers must balance (total debit = total credit); a book that starts out of
    balance carries the difference into every report. Only the arithmetic is checked here — whether an individual opening
    figure is right needs the previous books, which the agent does not hold."""
    from app.modules.accounts_agent.legal.compliance import LDraft
    dr = cr = Decimal("0")
    for a in s.db.query(Account).filter(Account.society_id == s.sid, Account.is_active == True):  # noqa: E712
        amt = _money(a.opening_balance)
        if not amt:
            continue
        if a.opening_type == "cr":
            cr += amt
        else:
            dr += amt
    diff = dr - cr
    if abs(diff) < Decimal("1"):
        return []
    return [LDraft("A-OPN-01", "accounting", "opening_balances", None, "SUSPECTED_ACCOUNTING_ANOMALY", "MEDIUM", 0.8,
                   f"Opening balances do not balance (difference {abs(diff):,.2f})",
                   f"The ledgers' opening balances total ₹{dr:,.2f} debit and ₹{cr:,.2f} credit, so the books open "
                   f"{'debit' if diff > 0 else 'credit'}-heavy by ₹{abs(diff):,.2f}. Every trial balance and balance sheet "
                   "inherits this difference.",
                   expected="Opening debits equal opening credits", actual=f"Difference ₹{abs(diff):,.2f}",
                   recommended="Compare the opening figures with the last audited balance sheet and correct the ledger "
                               "that is wrong (Accounts › Chart of accounts).",
                   evidence={"total_debit": str(dr), "total_credit": str(cr), "difference": str(diff)},
                   subject="opening")]


CHECKS = [chk_opening_balances]
