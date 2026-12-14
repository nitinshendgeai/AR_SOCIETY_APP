"""Audit phase 3 — scan checks from the 2014 model bye-laws (see services/byelaw_checks.py for the numbering note).
Findings are POTENTIAL at most: the bye-law copy and these rules are not verified in the Legal Library."""
from datetime import timedelta
from decimal import Decimal
from typing import List

from sqlalchemy import func

from app.modules.accounts.models.accounts import Account, FinancialYearClosing, Voucher, VoucherEntry

PETTY_CASH_LIMIT = Decimal("5000")          # model bye-law 143: cash kept overnight
BANKING_GRACE_DAYS = 3                      # ...excess to be banked within the next three days
FINALISE_WITHIN_DAYS = 45                   # model bye-law 145(a)
SOURCE = "2014 model bye-laws (adopted by the society; not yet verified in the Legal Library)"


def _inr(x) -> str:
    return f"₹{Decimal(str(x)):,.2f}"


def _cash_balance(s, as_at) -> Decimal:
    ids = [a.id for a in s.account_by_id.values() if a.is_cash and a.is_active]
    if not ids:
        return Decimal("0")
    opening = sum(((Decimal(str(a.opening_balance or 0)) * (1 if a.opening_type != "cr" else -1))
                   for a in s.account_by_id.values() if a.id in ids), Decimal("0"))
    dr, cr = (s.db.query(func.coalesce(func.sum(VoucherEntry.debit), 0), func.coalesce(func.sum(VoucherEntry.credit), 0))
              .join(Voucher, Voucher.id == VoucherEntry.voucher_id)
              .filter(Voucher.society_id == s.sid, VoucherEntry.account_id.in_(ids), Voucher.is_cancelled == False,  # noqa: E712
                      Voucher.approval_status == "approved", Voucher.voucher_date <= as_at).one())
    return opening + Decimal(str(dr)) - Decimal(str(cr))


def chk_cash_in_hand(s) -> List:
    """A-CASH-01: the cash balance is above ₹5,000 now AND was already above it three days ago, so it has not been banked
    within the three days the bye-law allows. Day-end balances are not stored, so this compares two dates, not every day."""
    from app.modules.accounts_agent.legal.compliance import LDraft
    now_bal, then_bal = _cash_balance(s, s.today), _cash_balance(s, s.today - timedelta(days=BANKING_GRACE_DAYS))
    if now_bal <= PETTY_CASH_LIMIT or then_bal <= PETTY_CASH_LIMIT:
        return []
    return [LDraft("A-CASH-01", "legal", "cash_handling", "cash", "POTENTIAL_NON_COMPLIANCE", "MEDIUM", 0.55,
                   f"Cash in hand is {_inr(now_bal)}, above the {_inr(PETTY_CASH_LIMIT)} limit, for over {BANKING_GRACE_DAYS} days",
                   f"Bye-law 143 of the {SOURCE} lets the Secretary or an authorised employee keep at most "
                   f"{_inr(PETTY_CASH_LIMIT)} overnight; any excess is to be banked within the next three days. The books show "
                   f"{_inr(then_bal)} {BANKING_GRACE_DAYS} days ago and {_inr(now_bal)} now.",
                   expected=f"At most {_inr(PETTY_CASH_LIMIT)} (excess banked within 3 days)", actual=_inr(now_bal),
                   recommended="Bank the excess cash, or record why it is held (and check the cash count against the books).",
                   evidence={"cash_now": str(now_bal), "cash_3_days_ago": str(then_bal), "limit": str(PETTY_CASH_LIMIT),
                             "clause": "143 (model, 2014)", "needs_professional_verification": True},
                   subject="cash-in-hand")]


def chk_year_end_finalisation(s) -> List:
    """A-YE-01: the previous financial year was not closed within 45 days of its end (model bye-law 145(a)). 'Closed in the
    books' is the nearest thing the system records to 'accounts finalised'; the statements themselves are prepared outside."""
    from app.modules.accounts.services.accounts_service import fiscal_year, fiscal_year_bounds
    from app.modules.accounts_agent.legal.compliance import LDraft
    this_start, _ = fiscal_year_bounds(fiscal_year(s.today))
    last_end = this_start - timedelta(days=1)
    last_fy = fiscal_year(last_end)
    if s.today <= last_end + timedelta(days=FINALISE_WITHIN_DAYS):
        return []
    from app.modules.accounts_agent.legal import calendar as compliance_calendar
    start, _basis = compliance_calendar.obligation_start(s.db, s.sid)
    if start and last_end < start:
        return []                                           # the society's obligations began after that year
    has_postings = s.db.query(Voucher.id).filter(Voucher.society_id == s.sid, Voucher.fiscal_year == last_fy,
                                                 Voucher.is_cancelled == False).first()  # noqa: E712
    if not has_postings:
        return []                                           # no books for that year: nothing to finalise
    closed = (s.db.query(FinancialYearClosing.id).filter(FinancialYearClosing.society_id == s.sid,
                                                         FinancialYearClosing.fiscal_year == last_fy,
                                                         FinancialYearClosing.reopened_at.is_(None)).first())
    if closed:
        return []
    due = last_end + timedelta(days=FINALISE_WITHIN_DAYS)
    return [LDraft("A-YE-01", "legal", "year_end", "audit", "POTENTIAL_NON_COMPLIANCE", "MEDIUM", 0.5,
                   f"Financial year {last_fy} has not been closed (due by {due})",
                   f"Bye-law 145(a) of the {SOURCE} requires the accounts of the preceding year to be finalised within 45 days of "
                   f"its close, i.e. by {due}. No year-end closing is recorded for {last_fy}.",
                   expected=f"{last_fy} closed by {due}", actual="No closing recorded",
                   recommended="Complete the year-end closing (Accounts › Year-end) once the statements are ready, or note why it is delayed.",
                   evidence={"fiscal_year": last_fy, "due": due.isoformat(), "clause": "145(a) (model, 2014)",
                             "needs_professional_verification": True},
                   subject=last_fy)]


CHECKS = [chk_cash_in_hand, chk_year_end_finalisation]
