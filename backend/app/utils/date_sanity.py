"""A date typed into the books has to be a plausible one. A typo in the year (2062 for 2026, 1926 for 2026) used to be
accepted and posted into a nonsense financial year such as "2098-99", where nobody would ever look for it."""
from datetime import date, timedelta

from fastapi import HTTPException

EARLIEST = date(2000, 1, 1)


def _fy_end(today: date) -> date:
    """31 March closing the financial year `today` falls in."""
    return date(today.year + (1 if today.month >= 4 else 0), 3, 31)


def voucher_date_limits(today: date) -> tuple:
    """(earliest, latest) date a voucher may carry: from 2000 to the end of the NEXT financial year (a cheque dated into the
    coming year, or a provision, is real; 2062 and 2099 are typos)."""
    return EARLIEST, _fy_end(today) + timedelta(days=365)


def check_voucher_date(d: date, today: date) -> None:
    lo, hi = voucher_date_limits(today)
    if d < lo or d > hi:
        raise HTTPException(422, f"The voucher date {d:%d %b %Y} looks wrong. Use a date from {lo:%d %b %Y} to {hi:%d %b %Y}.")


def check_payment_date(d: date, today: date) -> None:
    """A payment received is dated the day it was received: not before 2000 and not after today (the society's own today,
    so an evening in India is not "tomorrow"). The residents' own payment claims and the date correction already hold to this."""
    if d < EARLIEST:
        raise HTTPException(422, f"The payment date {d:%d %b %Y} looks wrong: it is before {EARLIEST:%d %b %Y}.")
    if d > today:
        raise HTTPException(422, f"The payment date {d:%d %b %Y} is in the future. Enter the date the money was received "
                                 f"(today is {today:%d %b %Y}).")
