"""The special levy arithmetic: what a society has to raise, and each flat's share of it. Pure functions, no database.

What is to be raised
    base         = cost of the works + other costs
    contingency  = base x contingency %
    professional = base x professional fees %      (architect, structural engineer, project manager)
    requirement  = base + contingency + professional
    to collect   = requirement - what the society already has set aside for it, never below zero, rounded up to a rupee

How it is shared (whole rupees, so the shares add up to exactly the amount to collect)
    equal : every charged flat pays the same
    area  : in proportion to carpet or built-up area, as held on the flat
The remainder left by rounding down goes to the flats with the largest fractions, so no flat is off by more than a rupee.
Flats the general body exempts are left out and the others carry the amount."""
import calendar
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional, Tuple

ZERO = Decimal("0")
CENT = Decimal("0.01")
RUPEE = Decimal("1")
BASES = ("equal", "area")


def cents(v: Decimal) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def _d(v) -> Decimal:
    return Decimal(str(v)) if v is not None else ZERO


@dataclass
class Requirement:
    works_cost: Decimal
    other_cost: Decimal = ZERO
    contingency_pct: Decimal = ZERO
    professional_pct: Decimal = ZERO
    fund_available: Decimal = ZERO


@dataclass
class Breakdown:
    base: Decimal
    contingency: Decimal
    professional: Decimal
    requirement: Decimal
    fund_available: Decimal
    amount_to_collect: Decimal            # whole rupees, rounded up
    notes: List[str] = field(default_factory=list)


def requirement(r: Requirement) -> Breakdown:
    base = _d(r.works_cost) + _d(r.other_cost)
    contingency = cents(base * _d(r.contingency_pct) / 100)
    professional = cents(base * _d(r.professional_pct) / 100)
    total = base + contingency + professional
    fund = _d(r.fund_available)
    notes: List[str] = []
    short = total - fund
    if short < 0:
        notes.append("The money already set aside covers the whole requirement, so nothing needs to be collected.")
        short = ZERO
    return Breakdown(base=cents(base), contingency=contingency, professional=professional, requirement=cents(total),
                     fund_available=cents(fund), amount_to_collect=short.to_integral_value(rounding=ROUND_CEILING), notes=notes)


@dataclass
class FlatInput:
    flat_id: str
    label: str
    area_sqft: Optional[float] = None
    exempt_reason: Optional[str] = None


@dataclass
class Share:
    flat_id: str
    label: str
    area_sqft: Optional[float]
    amount: Decimal
    exempt_reason: Optional[str] = None


def split(amount: Decimal, weights: List[Decimal]) -> List[Decimal]:
    """Share a whole-rupee amount over the weights in whole rupees, largest remainder first, so it adds up exactly."""
    total_w = sum(weights, ZERO)
    if not weights or total_w <= 0 or amount <= 0:
        return [ZERO for _ in weights]
    raw = [amount * w / total_w for w in weights]
    floors = [x.to_integral_value(rounding="ROUND_FLOOR") for x in raw]
    left = int(amount - sum(floors, ZERO))
    order = sorted(range(len(raw)), key=lambda i: (raw[i] - floors[i], -i), reverse=True)
    for i in order[:left]:
        floors[i] += RUPEE
    return floors


def allocate(amount: Decimal, basis: str, flats: List[FlatInput]) -> Tuple[List[Share], List[str]]:
    """Each flat's share, plus anything that stops the levy being worked out (blockers)."""
    blockers: List[str] = []
    charged = [f for f in flats if not f.exempt_reason]
    if not charged:
        blockers.append("Every flat is exempt, so there is nobody to charge.")
    if basis == "area":
        missing = [f.label for f in charged if not f.area_sqft or f.area_sqft <= 0]
        if missing:
            shown = ", ".join(missing[:8]) + (f" and {len(missing) - 8} more" if len(missing) > 8 else "")
            blockers.append(f"Area is missing for {len(missing)} flat(s): {shown}. Add it on the flat, or share the levy equally.")
    if blockers:
        return [Share(f.flat_id, f.label, f.area_sqft, ZERO, f.exempt_reason) for f in flats], blockers
    weights = [Decimal(str(f.area_sqft)) if basis == "area" else RUPEE for f in charged]
    parts = dict(zip((f.flat_id for f in charged), split(amount, weights)))
    return [Share(f.flat_id, f.label, f.area_sqft, parts.get(f.flat_id, ZERO), f.exempt_reason) for f in flats], blockers


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def instalments(amount: Decimal, count: int, first_due: date) -> List[Tuple[int, date, Decimal]]:
    """The share in `count` monthly instalments of whole rupees; the first carries any odd rupees."""
    if amount <= 0:
        return []
    each = (amount / count).to_integral_value(rounding="ROUND_FLOOR")
    rest = amount - each * count
    return [(i + 1, add_months(first_due, i), each + (rest if i == 0 else ZERO)) for i in range(count)]
