from datetime import date
from decimal import Decimal as D

from app.modules.levy.services.calculator import (
    FlatInput, Requirement, add_months, allocate, instalments, requirement, split,
)


def test_the_requirement_adds_contingency_and_fees_and_takes_off_the_fund():
    b = requirement(Requirement(D("1000000"), D("50000"), D("5"), D("4"), D("200000")))
    assert (b.base, b.contingency, b.professional) == (D("1050000.00"), D("52500.00"), D("42000.00"))
    assert b.requirement == D("1144500.00") and b.amount_to_collect == D("944500") and b.notes == []


def test_the_amount_to_collect_is_rounded_up_and_never_negative():
    assert requirement(Requirement(D("100000.20"))).amount_to_collect == D("100001")
    covered = requirement(Requirement(D("100000"), fund_available=D("150000")))
    assert covered.amount_to_collect == 0 and "covers the whole requirement" in covered.notes[0]


def test_a_split_adds_up_exactly_and_nobody_is_a_rupee_out():
    shares = split(D("100001"), [D(500), D(650), D(700), D(1000)])
    assert sum(shares) == D("100001") and shares == [D("17544"), D("22807"), D("24562"), D("35088")]
    even = split(D("100"), [D(1), D(1), D(1)])
    assert sorted(even) == [D(33), D(33), D(34)] and sum(even) == 100
    assert split(D("0"), [D(1)]) == [D(0)] and split(D("10"), []) == []


def _flats(*areas, exempt=()):
    return [FlatInput(str(i), f"A {i}", a, "Excused" if i in exempt else None) for i, a in enumerate(areas)]


def test_an_equal_levy_ignores_area_and_skips_the_exempt():
    shares, blockers = allocate(D("1000"), "equal", _flats(None, 500, 900, exempt=(1,)))
    assert blockers == [] and [s.amount for s in shares] == [D(500), D(0), D(500)]
    assert shares[1].exempt_reason == "Excused"


def test_an_area_levy_needs_every_charged_flat_to_have_an_area():
    shares, blockers = allocate(D("1000"), "area", _flats(500, None, 0, 700))
    assert len(blockers) == 1 and "Area is missing for 2 flat(s)" in blockers[0] and all(s.amount == 0 for s in shares)
    ok, none = allocate(D("1000"), "area", _flats(500, None, 700, exempt=(1,)))     # the flat without an area is exempt
    assert none == [] and sum(s.amount for s in ok) == 1000
    _, everyone = allocate(D("1000"), "equal", _flats(1, 2, exempt=(0, 1)))
    assert "nobody to charge" in everyone[0]


def test_instalments_are_monthly_whole_rupees_and_the_first_takes_the_odd_ones():
    plan = instalments(D("1000"), 3, date(2027, 1, 31))
    assert [(n, d, a) for n, d, a in plan] == [(1, date(2027, 1, 31), D(334)), (2, date(2027, 2, 28), D(333)), (3, date(2027, 3, 31), D(333))]
    assert sum(a for _, _, a in plan) == 1000
    assert instalments(D("0"), 3, date(2027, 1, 1)) == []
    assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15) and add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
