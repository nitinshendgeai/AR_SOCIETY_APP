from datetime import date
from decimal import Decimal as D

from app.modules.fd_register.services.calculator import (
    accrued_between, accrued_interest, expected_total_interest, maturity_from_tenure, maturity_value, total_interest,
)

S, M = date(2026, 4, 1), date(2027, 4, 1)          # exactly 365 days


def test_a_cumulative_deposit_compounds_every_quarter():
    # 1,00,000 at 7% for one year, compounded quarterly: 100000 x (1 + 0.07/4)^4
    assert maturity_value(D(100000), D("7"), S, M, "cumulative", "quarterly") == D("107185.90")
    assert total_interest(D(100000), D("7"), S, M, "cumulative", "quarterly") == D("7185.90")
    assert maturity_value(D(100000), D("7"), S, M, "cumulative", "yearly") == D("107000.00")


def test_a_payout_deposit_returns_the_principal_and_earns_simple_interest():
    assert maturity_value(D(100000), D("7"), S, M, "quarterly", "quarterly") == D("100000.00")
    assert total_interest(D(100000), D("7"), S, M, "quarterly", "quarterly") == D("7000.00")
    assert expected_total_interest(D(100000), D(100000), D("7"), S, M, "monthly", "quarterly") == D("7000.00")


def test_accrual_runs_from_nothing_to_the_maturity_value():
    mv = D("107185.90")
    kw = dict(principal=D(100000), maturity_amount=mv, rate_pct=D("7"), start=S, maturity=M, payout="cumulative", compounding="quarterly")
    assert accrued_interest(as_of=S, **kw) == 0
    assert accrued_interest(as_of=date(2026, 1, 1), **kw) == 0                 # before it started
    assert accrued_interest(as_of=M, **kw) == D("7185.90")
    assert accrued_interest(as_of=date(2030, 1, 1), **kw) == D("7185.90")      # never past maturity
    half = accrued_interest(as_of=date(2026, 9, 30), **kw)
    assert D("3500") < half < D("3650")                                        # growing, so a little over half-simple


def test_accrual_follows_the_banks_maturity_value_and_stops_when_closed():
    kw = dict(principal=D(100000), maturity_amount=D("108000"), rate_pct=D("7"), start=S, maturity=M, payout="cumulative", compounding="quarterly")
    assert accrued_interest(as_of=M, **kw) == D("8000.00")
    stopped = accrued_interest(as_of=M, stop=date(2026, 10, 1), **kw)
    assert stopped == accrued_interest(as_of=date(2026, 10, 1), **kw) and 0 < stopped < D("8000")


def test_a_financial_year_takes_only_its_own_days():
    kw = dict(principal=D(100000), maturity_amount=D("107000"), rate_pct=D("7"), start=date(2026, 10, 1), maturity=date(2027, 10, 1),
              payout="yearly", compounding="quarterly")
    fy1 = accrued_between(from_day=date(2026, 4, 1), to_day=date(2027, 4, 1), **kw)        # six months of it
    fy2 = accrued_between(from_day=date(2027, 4, 1), to_day=date(2028, 4, 1), **kw)
    assert D("3400") < fy1 < D("3600") and abs((fy1 + fy2) - D("7000")) < D("1")


def test_tenure_adds_months_then_days():
    assert maturity_from_tenure(date(2026, 8, 31), months=6) == date(2027, 2, 28)
    assert maturity_from_tenure(date(2026, 4, 1), months=12, days=1) == date(2027, 4, 2)
