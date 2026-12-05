"""Fixed deposit arithmetic. Pure functions, no database.

A cumulative deposit earns interest that is added to the principal every period (quarterly is the usual rule at banks),
and everything is paid at maturity. A payout deposit pays the interest out every month, quarter, half-year or year and
returns only the principal at maturity.

The value of a deposit part-way through is worked out by growing it evenly across its life, so the figure reaches the
bank's maturity value exactly on the maturity date. The bank's own certificate can replace the maturity value worked out
here, and the accrual then follows it."""
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
COMPOUNDING = {"monthly": 12, "quarterly": 4, "half_yearly": 2, "yearly": 1}
PAYOUTS = ("cumulative", "monthly", "quarterly", "half_yearly", "yearly")


def money(v) -> Decimal:
    return Decimal(str(v)).quantize(CENT, rounding=ROUND_HALF_UP)


def years_between(start: date, end: date) -> float:
    return max((end - start).days, 0) / 365.0


def total_interest(principal: Decimal, rate_pct: Decimal, start: date, maturity: date, payout: str, compounding: str) -> Decimal:
    """Interest over the whole term as the rate works out, before any override."""
    years = years_between(start, maturity)
    p, r = float(principal), float(rate_pct)
    if payout == "cumulative":
        n = COMPOUNDING[compounding]
        return money(p * ((1 + r / (100 * n)) ** (n * years) - 1))
    return money(p * r / 100 * years)


def maturity_value(principal: Decimal, rate_pct: Decimal, start: date, maturity: date, payout: str, compounding: str) -> Decimal:
    """What the bank pays on the maturity date: principal and compounded interest, or just the principal for a payout deposit."""
    if payout == "cumulative":
        return money(principal + total_interest(principal, rate_pct, start, maturity, payout, compounding))
    return money(principal)


def expected_total_interest(principal: Decimal, maturity_amount: Decimal, rate_pct: Decimal, start: date, maturity: date,
                            payout: str, compounding: str) -> Decimal:
    """Interest over the whole term, following the bank's maturity value where one is held."""
    if payout == "cumulative":
        return money(Decimal(maturity_amount) - Decimal(principal))
    return total_interest(principal, rate_pct, start, maturity, payout, compounding)


def accrued_interest(principal: Decimal, maturity_amount: Decimal, rate_pct: Decimal, start: date, maturity: date,
                     payout: str, compounding: str, as_of: date, stop: Optional[date] = None) -> Decimal:
    """Interest earned from the start up to `as_of` (not counting that day), growing evenly towards the maturity value.
    `stop` is the day the deposit was closed, after which nothing more accrues."""
    end = min(as_of, stop) if stop else as_of
    term = (maturity - start).days
    if term <= 0 or end <= start:
        return ZERO
    done = min((end - start).days, term)
    p = float(principal)
    if payout == "cumulative":
        grown = float(maturity_amount) / p if p else 1.0
        return money(p * (grown ** (done / term) - 1))
    return money(float(total_interest(principal, rate_pct, start, maturity, payout, compounding)) * done / term)


def accrued_between(principal: Decimal, maturity_amount: Decimal, rate_pct: Decimal, start: date, maturity: date,
                    payout: str, compounding: str, from_day: date, to_day: date, stop: Optional[date] = None) -> Decimal:
    """Interest earned from `from_day` up to `to_day` (the day before is the last that counts), e.g. a financial year."""
    kw = dict(principal=principal, maturity_amount=maturity_amount, rate_pct=rate_pct, start=start, maturity=maturity,
              payout=payout, compounding=compounding, stop=stop)
    return money(accrued_interest(as_of=to_day, **kw) - accrued_interest(as_of=from_day, **kw))


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    m += 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    return date(y, m, 28)


def maturity_from_tenure(start: date, months: int = 0, days: int = 0) -> date:
    return add_months(start, months) + timedelta(days=days)
