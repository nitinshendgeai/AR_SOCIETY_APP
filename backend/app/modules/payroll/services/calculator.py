"""The pay calculation, kept free of the database so every rule can be tested on plain numbers.

Rules (all of them are stated on the payslip's notes when they bite):
  * Paid days = present (overtime days included) + half days at 0.5 + paid leave + holidays, never more than the
    working days of the structure (26 by default: the weekly offs are inside the monthly salary).
  * Each earning component is the monthly amount times paid days / working days.
  * Overtime = overtime hours x the structure's hourly rate; with none set, basic / working days / 8 x the society's
    overtime multiplier.
  * PF employee = rate x earned basic (capped at the PF wage ceiling when the society caps it), to the nearest rupee.
  * ESI applies only while the structure's monthly gross is within the ESI ceiling; employee ESI = rate x the month's
    gross, rounded up to the next rupee.
  * Deductions never take pay below zero: PF, ESI and TDS first, then any manual deduction, then advance recovery
    (oldest advance first, each at most its monthly recovery and what is still owed)."""
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import List, Optional, Sequence, Tuple

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
RUPEE = Decimal("1")
HUNDRED = Decimal(100)


def cents(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def rupee(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(RUPEE, rounding=ROUND_HALF_UP).quantize(CENT)


def rupee_up(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(RUPEE, rounding=ROUND_CEILING).quantize(CENT)


@dataclass
class Structure:
    basic: Decimal
    hra: Decimal = ZERO
    conveyance: Decimal = ZERO
    medical: Decimal = ZERO
    special: Decimal = ZERO
    shift_allowance: Decimal = ZERO
    pf_pct: Decimal = Decimal("12")
    esi_pct: Decimal = Decimal("0.75")
    tds: Decimal = ZERO
    overtime_rate: Optional[Decimal] = None
    working_days: int = 26

    @property
    def monthly_gross(self) -> Decimal:
        return self.basic + self.hra + self.conveyance + self.medical + self.special + self.shift_allowance


@dataclass
class Attendance:
    present: int = 0
    half: int = 0
    leave: int = 0
    holiday: int = 0
    absent: int = 0
    overtime_hours: Decimal = ZERO


@dataclass
class Rules:
    pf_ceiling: Decimal
    pf_cap: bool
    pf_employer_pct: Decimal
    esi_ceiling: Decimal
    esi_employer_pct: Decimal
    overtime_multiplier: Decimal


@dataclass
class OpenAdvance:
    id: object
    monthly_recovery: Decimal
    outstanding: Decimal


@dataclass
class Result:
    paid_days: Decimal = ZERO
    basic: Decimal = ZERO
    hra: Decimal = ZERO
    conveyance: Decimal = ZERO
    medical: Decimal = ZERO
    special: Decimal = ZERO
    shift_allowance: Decimal = ZERO
    overtime_pay: Decimal = ZERO
    bonus: Decimal = ZERO
    gross: Decimal = ZERO
    pf_employee: Decimal = ZERO
    esi_employee: Decimal = ZERO
    tds: Decimal = ZERO
    other_deduction: Decimal = ZERO
    advance_recovery: Decimal = ZERO
    total_deductions: Decimal = ZERO
    net: Decimal = ZERO
    pf_employer: Decimal = ZERO
    esi_employer: Decimal = ZERO
    pf_applies: bool = False
    esi_applies: bool = False
    advance_lines: List[Tuple[object, Decimal]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


def check_pf(s: Structure) -> Tuple[bool, str]:
    if s.pf_pct <= 0:
        return False, "The salary structure has no PF rate, so PF is not deducted."
    return True, f"PF is deducted at {s.pf_pct}% of basic."


def check_esi(s: Structure, rules: Rules) -> Tuple[bool, str]:
    if s.esi_pct <= 0:
        return False, "The salary structure has no ESI rate, so ESI is not deducted."
    if s.monthly_gross > rules.esi_ceiling:
        return False, (f"Monthly gross Rs. {s.monthly_gross:,.2f} is above the ESI ceiling of Rs. "
                       f"{rules.esi_ceiling:,.2f}, so ESI does not apply.")
    return True, (f"Monthly gross Rs. {s.monthly_gross:,.2f} is within the ESI ceiling of Rs. "
                  f"{rules.esi_ceiling:,.2f}; ESI is deducted at {s.esi_pct}%.")


def calculate(s: Structure, a: Attendance, rules: Rules, bonus: Decimal = ZERO, other_deduction: Decimal = ZERO,
              advances: Sequence[OpenAdvance] = ()) -> Result:
    r = Result(bonus=cents(bonus))
    days = max(s.working_days, 1)
    paid = min(Decimal(days), Decimal(a.present) + Decimal(a.half) / 2 + Decimal(a.leave) + Decimal(a.holiday))
    r.paid_days = paid.quantize(CENT)
    if paid <= 0 and r.bonus <= 0:
        r.notes.append("No paid days this month: nothing is payable.")
        return r
    factor = paid / Decimal(days)
    r.basic, r.hra = cents(s.basic * factor), cents(s.hra * factor)
    r.conveyance, r.medical = cents(s.conveyance * factor), cents(s.medical * factor)
    r.special, r.shift_allowance = cents(s.special * factor), cents(s.shift_allowance * factor)
    if a.overtime_hours > 0:
        rate = s.overtime_rate if s.overtime_rate else s.basic / Decimal(days) / 8 * rules.overtime_multiplier
        r.overtime_pay = cents(a.overtime_hours * rate)
    r.gross = (r.basic + r.hra + r.conveyance + r.medical + r.special + r.shift_allowance + r.overtime_pay + r.bonus)

    r.pf_applies, _ = check_pf(s)
    if r.pf_applies:
        base = min(r.basic, rules.pf_ceiling) if rules.pf_cap else r.basic
        r.pf_employee = rupee(base * s.pf_pct / HUNDRED)
        r.pf_employer = rupee(base * rules.pf_employer_pct / HUNDRED)
        if rules.pf_cap and r.basic > rules.pf_ceiling:
            r.notes.append(f"PF is on the ceiling of Rs. {rules.pf_ceiling:,.2f}, not the full basic.")
    r.esi_applies, why = check_esi(s, rules)
    if r.esi_applies:
        r.esi_employee = rupee_up(r.gross * s.esi_pct / HUNDRED)
        r.esi_employer = rupee_up(r.gross * rules.esi_employer_pct / HUNDRED)
    elif s.esi_pct > 0:
        r.notes.append(why)

    available = r.gross
    for attr in ("pf_employee", "esi_employee"):
        take = min(getattr(r, attr), available)
        if take < getattr(r, attr):
            r.notes.append(f"{'PF' if attr == 'pf_employee' else 'ESI'} was limited because pay is too low to cover it.")
        setattr(r, attr, take)
        available -= take
    r.tds = min(cents(s.tds), available)
    if r.tds < cents(s.tds):
        r.notes.append("TDS was limited because pay is too low to cover it.")
    available -= r.tds
    r.other_deduction = min(cents(other_deduction), available)
    if r.other_deduction < cents(other_deduction):
        r.notes.append("The deduction was limited so that pay does not go below zero.")
    available -= r.other_deduction
    for adv in advances:
        if available <= 0:
            r.notes.append("Advance recovery was skipped: nothing is left after other deductions.")
            break
        take = min(adv.monthly_recovery, adv.outstanding, available)
        if take > 0:
            r.advance_lines.append((adv.id, cents(take)))
            available -= take
        if take < min(adv.monthly_recovery, adv.outstanding):
            r.notes.append("Advance recovery was limited so that pay does not go below zero.")
    r.advance_recovery = sum((x[1] for x in r.advance_lines), ZERO)
    r.total_deductions = r.pf_employee + r.esi_employee + r.tds + r.other_deduction + r.advance_recovery
    r.net = r.gross - r.total_deductions
    return r
