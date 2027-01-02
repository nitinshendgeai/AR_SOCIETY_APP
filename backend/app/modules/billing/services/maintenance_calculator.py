"""
MaintenanceCalculator — turns a society's charge heads and rules into
per-flat bill lines. Used for both the preview and actual generation, so
the two can never disagree.

How each piece is worked out (Maharashtra model bye-laws 13(c), 65-71,
as amended by the MCS (Amendment) Rules 2026; the same building blocks
cover RWAs elsewhere):

- Charge heads (see ChargeBasis): fixed per flat, ₹/sq ft, % p.a. of the
  flat's construction cost (sinking fund 0.25%, repair fund 0.75%), an
  annual budget split equally or by area, or per allotted parking slot.
  Every monthly rate is multiplied by the number of months the cycle
  covers (quarterly = 3, etc).
- Non-occupancy: flats let out to tenants pay X% (max 10%) of the
  service-charge heads only.
- GST (when the society is registered): 18% on every GST-applicable line,
  but only once the flat's monthly contribution exceeds ₹7,500 — and then
  on the whole amount, not just the excess.
- Budget from expenses: a charge head can take its amount from what was
  actually spent on the expense ledgers linked to its element instead of its
  typed amount - either as a trailing, annualised average (budget_suggestions.py)
  or, in period mode, as the approved expenses of the cycle's own period shared
  out exactly over the flats billed (period_expenses.py).
- Fines and additional charges on one flat (FlatCharge): every active one
  goes on the flat's bill — fines as non-interest-bearing penalty lines,
  additional charges as their own lines.
- Interest on arrears: simple interest at the society's rate on the
  unpaid principal of earlier issued bills, from their due date (+ grace)
  or from where it was last billed, up to this bill's date. Each part of a
  bill bears interest only for the days it was unpaid: a payment stops the
  interest on what it paid from the day it was received, and a bill paid late
  carries interest for the days it was late, on the next bill.
"""
import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from typing import Dict, List, Optional, Tuple
from uuid import UUID

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.models.flat import Flat, OccupancyStatus
from app.modules.billing.models.billing import (
    BillingCycle, BillStatus, ChargeBasis, ChargeType, CycleFrequency,
    FlatCharge, FlatChargeKind, FlatChargeStatus, InterestWaiver,
    MaintenanceBill, PaymentAllocation, MaintenanceChargeConfig, MaintenanceSettings, ReconciliationStatus,
)
from app.modules.billing.services.credit_ledger import flat_charge_credit, head_credit
from app.modules.billing.services.period_expenses import (
    AREA_BASES, AllocationResult, allocate_exact, is_period_head, method_for, period_spend,
)

CENT = Decimal("0.01")
ZERO = Decimal(0)
# The vehicle kinds that pay a parking head's two-wheeler rate (VehicleType values).
TWO_WHEELER_TYPES = {"motorcycle", "scooter", "bicycle"}
# The lengths a cycle can state outright. "Monthly" is not one of them: it is what a cycle is saved as when nothing
# was said (the app never says), so its length is read from its dates, as a custom cycle's is.
FREQUENCY_MONTHS = {
    CycleFrequency.QUARTERLY: 3,
    CycleFrequency.HALF_YEARLY: 6,
    CycleFrequency.YEARLY: 12,
}
INTEREST_BEARING = (BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE)


def money(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def _n(value, places: int = 4) -> str:
    """A number for a calculation note: thousands separated, up to `places` decimals, no trailing zeros (1,500 / 2.4907)."""
    text = f"{Decimal(value):,.{places}f}".rstrip("0").rstrip(".")
    return text or "0"


def _rs(value) -> str:
    return "₹" + _n(value)


def _mo(months) -> str:
    return f"{_n(months, 6)} mo"


def round_to_rupee(amount) -> Decimal:
    """What to add to `amount` to make it a whole rupee: the nearest, half a rupee up (e.g. 1,234.50 -> +0.50,
    1,234.49 -> -0.49)."""
    amount = Decimal(amount)
    return money(amount.quantize(Decimal(1), rounding=ROUND_HALF_UP) - amount)


def round_up_to_step(amount, step) -> Decimal:
    """What to add to `amount` to take it up to the next multiple of `step` (50): nothing if it already is one.
    1,234.56 -> +15.44 (1,250); 1,200.01 -> +49.99 (1,250); 1,260.00 -> +40.00 (1,300); 1,200.00 -> 0."""
    amount, step = Decimal(amount), Decimal(step)
    if step <= 0:
        return ZERO
    steps = (amount / step).to_integral_value(rounding=ROUND_CEILING)
    return money(steps * step - amount)


def cycle_months(cycle: BillingCycle) -> int:
    """The months a cycle charges for: 1 Apr - 30 Jun is 3."""
    months = FREQUENCY_MONTHS.get(cycle.frequency)
    if months:
        return months
    by_dates = calendar_months(cycle.cycle_start, cycle.cycle_end)
    return max(1, int(by_dates.quantize(Decimal(1), rounding=ROUND_HALF_UP)))


def calendar_months(start: date, end: date) -> Decimal:
    """The months from `start` to `end` inclusive, a part of a month by its days: 12 Jan – 31 Jan is 20/31."""
    total, cur = ZERO, start
    while cur <= end:
        days_in_month = calendar.monthrange(cur.year, cur.month)[1]
        month_end = date(cur.year, cur.month, days_in_month)
        last = min(month_end, end)
        total += Decimal((last - cur).days + 1) / Decimal(days_in_month)
        cur = month_end + timedelta(days=1)
    return total.quantize(Decimal("0.000001"))


def months_to_bill(start: date, cycle: BillingCycle) -> Decimal:
    """How many months a flat is charged for when its bill runs from `start` to the end of `cycle`. The cycle's own
    length is `cycle_months` (so a bill that starts with the cycle is charged exactly as before); days before the
    cycle are charged by calendar month, days of the cycle that the flat was not yet there for by the cycle's share."""
    whole = Decimal(cycle_months(cycle))
    if start > cycle.cycle_end:
        return ZERO
    if start >= cycle.cycle_start:
        length = (cycle.cycle_end - cycle.cycle_start).days + 1
        return (whole * Decimal((cycle.cycle_end - start).days + 1) / Decimal(length)).quantize(Decimal("0.000001"))
    return whole + calendar_months(start, cycle.cycle_start - timedelta(days=1))


def default_settings(society_id) -> MaintenanceSettings:
    """Unsaved settings carrying the column defaults (SQLAlchemy only
    applies those on INSERT)."""
    return MaintenanceSettings(
        society_id=society_id, construction_cost_per_sqft=None,
        interest_rate_pct=Decimal(12), interest_grace_days=0,
        non_occupancy_pct=ZERO, gst_enabled=False,
        gst_rate_pct=Decimal(18), gst_threshold_monthly=Decimal(7500), round_to_rupee=False, round_up_step=0,
        bill_layout="standard", particulars_order="amount",
    )


@dataclass
class LineDraft:
    charge_type: ChargeType
    description: str
    amount: Decimal
    gst_applicable: bool = False
    is_service: bool = False
    tax_percent: Decimal = ZERO
    tax_amount: Decimal = ZERO
    flat_charge_id: Optional[UUID] = None   # set when the line is a fine / additional charge on this flat
    allocation_charge_id: Optional[UUID] = None   # set when the line is a flat's share of a period-expense pool
    calc: str = ""                                # how the amount was worked out, from the charge head's configuration
    source: str = ""                              # how the head bills: "actual" expenses, "average" spend, or "typed" rate
    charge_config_id: Optional[UUID] = None       # the charge head that billed the line
    credit_ledger_id: Optional[UUID] = None       # fixed ledger for the line; None: the standard posting rules
    recurring: bool = False                       # a recurring additional charge (billed again each period)

    @property
    def total(self) -> Decimal:
        return self.amount + self.tax_amount


def _split_interest(rows: List[dict], total: Decimal) -> List[dict]:
    """Give each earlier bill its share of the interest charged, in whole paise that add up to exactly `total` (the
    largest remainders get the odd paise), so the working on the bill agrees with the Interest line."""
    if not rows or total <= 0:
        return []
    cents = [int((r["raw"] * 100).to_integral_value(rounding=ROUND_FLOOR)) for r in rows]
    short = int(total * 100) - sum(cents)
    order = sorted(range(len(rows)), key=lambda i: rows[i]["raw"] * 100 - cents[i], reverse=True)
    for i in order[:max(short, 0)]:
        cents[i] += 1
    out = []
    for r, c in zip(rows, cents):
        item = {k: v for k, v in r.items() if k != "raw"}
        item["interest"] = str((Decimal(c) / 100).quantize(CENT))
        out.append(item)
    return out


@dataclass
class FlatBillDraft:
    flat: Flat
    period_start: Optional[date] = None      # the days this bill charges for
    period_end: Optional[date] = None
    months: Decimal = Decimal(1)
    lines: List[LineDraft] = field(default_factory=list)
    previous_dues: Decimal = ZERO
    interest_bills: List[MaintenanceBill] = field(default_factory=list)
    interest_adjusted: bool = False          # a waiver changed the interest on this bill
    interest_working: List[dict] = field(default_factory=list)   # interest per earlier bill, printed on the bill
    round_off: Decimal = ZERO                # to the whole rupee, when the society rounds its bills

    @property
    def subtotal(self) -> Decimal:
        return money(sum((l.amount for l in self.lines), ZERO))

    @property
    def tax(self) -> Decimal:
        return money(sum((l.tax_amount for l in self.lines), ZERO))

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.tax + self.round_off


class MaintenanceCalculator:

    def __init__(self, db: Session, society_id: UUID):
        self.db = db
        self.society_id = society_id
        self.settings = db.query(MaintenanceSettings).filter(
            MaintenanceSettings.society_id == society_id).first() or default_settings(society_id)
        self.charges = db.query(MaintenanceChargeConfig).filter(
            MaintenanceChargeConfig.society_id == society_id,
            MaintenanceChargeConfig.is_active == True,
        ).all()
        self.flats = db.query(Flat).filter(
            Flat.wing.has(society_id=society_id), Flat.is_active == True,
        ).all()
        self.total_area = sum((Decimal(str(f.area_sqft)) for f in self.flats if f.area_sqft), ZERO)
        self.parking = self._parking_by_flat()
        self.zone_slots = self._zone_slots()        # zone id -> {flat id: slots held} (zone-only heads)
        self.zone_capacity = self._zone_capacity()  # zone id -> every slot the zone has, allotted or not
        self.two_wheeler_flats = self._flats_with_two_wheeler()
        self._skip_bikes_of_rented_flats()
        self.warnings: List[str] = []
        # Warnings the month-end checklist already shows (as rows with their own fix), so the preview can leave
        # them out of the plain warning list
        self.checklist_warnings: List[str] = []
        self._auto_rate: Dict[UUID, Decimal] = {}
        self.allocations: Dict[UUID, AllocationResult] = {}      # charge id -> its period-expense allocation
        # A partial regenerate leaves the flats whose bills are already issued or paid alone: they are not billed
        # again, and what their bills took of each period-expense head's pool (charge id -> amount) is not shared out
        # again.
        self.skip_flats: set = set()
        # False: arrears are carried on the bill but no interest is worked out on them (the person making the bills
        # chose not to charge it this time); nothing is marked as counted, so a later cycle can still charge it.
        self.charge_interest: bool = True
        self.pool_taken: Dict[UUID, Decimal] = {}
        # Bills made for some flats only (see BillingService.generate_selected_bills): each flat's share of an expense
        # is its share of the WHOLE cycle, so the batches add up to the expense, whichever flats are in each batch.
        self.whole_share: bool = False
        self.flat_charges = self._flat_charges_by_flat()
        self.waivers = self._waivers_by_flat()
        self._all_charges = list(self.charges)
        # What stops these bills from being made: a fund charge with no valid ledger (see credit_ledger.py)
        self.ledger_problems: List[str] = []
        self.blockers: List[str] = []                  # everything that stops them, for the preview to show
        self._head_credits: Dict[UUID, tuple] = {}
        self._flat_credits: Dict[tuple, tuple] = {}

    # ── Which heads apply, and where their money goes ────────────────────────

    def _apply_effective_dates(self, cycle: BillingCycle) -> None:
        """Only the heads in force during the cycle are billed. Both dates are inclusive and judged against the billing
        cycle, as for a fine or additional charge; a head in force for any part of the cycle is billed for all of it."""
        self.charges = []
        for c in self._all_charges:
            if c.effective_from and c.effective_from > cycle.cycle_end:
                self.warnings.append(f"{c.name}: not billed - it starts on {c.effective_from:%d %b %Y}.")
            elif c.effective_to and c.effective_to < cycle.cycle_start:
                self.warnings.append(f"{c.name}: not billed - it ended on {c.effective_to:%d %b %Y}.")
            else:
                self.charges.append(c)
        # Two heads for the same thing in force in this cycle would both be billed: say so, so it is fixed before issue.
        seen: Dict = {}
        for c in self.charges:
            key = ("element", c.element_id) if c.element_id else ("name", (c.name or "").strip().lower())
            if key in seen:
                self.warnings.append(
                    f"{c.name}: billed twice in this cycle - two heads for it are in force on the same days "
                    f"(“{seen[key].name}” and this one). End one of them so each cycle bills one.")
            else:
                seen[key] = c

    def _ledger_for(self, result: tuple) -> Optional[UUID]:
        ledger_id, problem = result
        if problem and problem not in self.ledger_problems:
            self.ledger_problems.append(problem)
        return ledger_id

    def _head_credit(self, charge: MaintenanceChargeConfig) -> Optional[UUID]:
        if charge.id not in self._head_credits:
            self._head_credits[charge.id] = head_credit(self.db, self.society_id, charge)
        return self._ledger_for(self._head_credits[charge.id])

    def _flat_charge_credit(self, fc: FlatCharge) -> Optional[UUID]:
        # A levy puts the same charge on every flat: look its ledger up once. A problem names the charge's title, so
        # only answers without one are shared.
        key = (fc.kind, fc.credit_ledger_id, fc.charge_type, fc.source_type)
        result = self._flat_credits.get(key)
        if result is None:
            result = flat_charge_credit(self.db, self.society_id, fc)
            if result[1] is None:
                self._flat_credits[key] = result
        return self._ledger_for(result)

    def _flat_charges_by_flat(self) -> Dict[UUID, List[FlatCharge]]:
        rows = self.db.query(FlatCharge).filter(
            FlatCharge.society_id == self.society_id,
            FlatCharge.status == FlatChargeStatus.ACTIVE,
            FlatCharge.is_active == True,  # noqa: E712
        ).order_by(FlatCharge.effective_date, FlatCharge.created_at).all()
        by_flat: Dict[UUID, List[FlatCharge]] = defaultdict(list)
        for c in rows:
            by_flat[c.flat_id].append(c)
        return by_flat

    def _waivers_by_flat(self) -> Dict[UUID, List[InterestWaiver]]:
        """Each flat's interest concessions, newest first (the newest wins where they overlap)."""
        rows = self.db.query(InterestWaiver).filter(
            InterestWaiver.society_id == self.society_id,
            InterestWaiver.status == "active",
            InterestWaiver.is_active == True,  # noqa: E712
        ).order_by(InterestWaiver.created_at.desc()).all()
        by_flat: Dict[UUID, List[InterestWaiver]] = defaultdict(list)
        for w in rows:
            by_flat[w.flat_id].append(w)
        return by_flat

    def _apply_expense_budgets(self, bill_date: date) -> None:
        """Charge heads set to budget from expenses: work out their rate from
        the linked expense ledgers (heads with no expenses keep the typed amount)."""
        from app.modules.billing.services.budget_suggestions import ExpenseBudgets
        self._auto_rate = {}
        auto = [c for c in self.charges if c.auto_from_expenses and c.element_id and not is_period_head(c)]
        for months in sorted({c.expense_months or 12 for c in auto}):
            budgets = ExpenseBudgets(self.db, self.society_id, months, bill_date)
            for c in (c for c in auto if (c.expense_months or 12) == months):
                rate = budgets.rate_for(c, len(self.flats), self.total_area)
                if rate is None:
                    self.warnings.append(
                        f"{c.name}: no expenses are recorded on its linked expense ledgers in the last "
                        f"{months} month(s) — billed at the typed amount.")
                else:
                    self._auto_rate[c.id] = rate

    def _checklist_note(self, message: str) -> None:
        self.warnings.append(message)
        self.checklist_warnings.append(message)

    def _apply_period_allocations(self, cycle: BillingCycle,
                                  periods: Dict[UUID, Tuple[date, date, Decimal]]) -> None:
        """Period-mode heads: share each head's pool of approved expenses (dated inside the cycle) over the flats that
        are billed in this run. A flat's weight is its area (area bases) or one (equal bases), times the share of the
        cycle it is billed for. A head with nothing spent in the period puts no line on any bill."""
        self.allocations = {}
        heads = [c for c in self.charges if is_period_head(c)]
        if not heads:
            return
        spend = period_spend(self.db, self.society_id, cycle.cycle_start, cycle.cycle_end)
        whole = Decimal(cycle_months(cycle))
        for charge in heads:
            area_based = (charge.basis or ChargeBasis.FIXED) in AREA_BASES
            sources = spend.pools.get(charge.element_id, [])
            spent = spend.total(charge.element_id)
            taken = self.pool_taken.get(charge.id, ZERO)
            pool = spent - taken
            weights: Dict[UUID, Decimal] = {}
            weights_all: Dict[UUID, Decimal] = {}
            no_area = 0
            for flat in self.flats:
                period = periods.get(flat.id)
                if period is None:
                    continue
                share = min(Decimal(1), period[2] / whole) if whole else Decimal(1)
                if charge.parking_zone_id:
                    # Zone-only head: only the holders of slots in that zone, each weighted by its slots held
                    slots = self._slots_in_zone(charge, flat)
                    if slots:
                        weights[flat.id] = slots * share
                    continue
                if area_based:
                    area = Decimal(str(flat.area_sqft)) if flat.area_sqft else ZERO
                    if area <= 0:
                        no_area += 1
                    w = area * share
                else:
                    w = share
                weights_all[flat.id] = w
                if flat.id not in self.skip_flats:
                    weights[flat.id] = w
            if self.whole_share:
                # This batch's part of the expense: its flats' shares of the whole cycle's weight, never the whole pool
                whole_w = sum((w for w in weights_all.values() if w > 0), ZERO)
                batch_w = sum((w for w in weights.values() if w > 0), ZERO)
                pool = money(spent * batch_w / whole_w) if whole_w else ZERO
                taken = ZERO
            pending = spend.pending.get(charge.element_id, ZERO)
            label = f"{charge.name}: "
            window = f"{cycle.cycle_start:%d %b %Y} – {cycle.cycle_end:%d %b %Y}"
            if pending > 0:
                self._checklist_note(
                    f"{label}₹{pending:,.2f} of expenses in {window} are still waiting for approval and are not "
                    f"included — approve them first if they should be billed.")
            if no_area:
                self.warnings.append(f"{label}{no_area} flat(s) have no area set and carry none of this head.")
            if charge.parking_zone_id and not weights:
                self.warnings.append(f"{label}no flat holds a slot in its parking zone — nothing is billed for this head.")
            if taken > 0 and pool <= 0:
                self._checklist_note(
                    f"{label}the approved expenses in {window} (₹{spent:,.2f}) are already covered by bills that were "
                    f"issued (₹{taken:,.2f}) — nothing more is billed for this head.")
                continue
            if pool <= 0:
                self._checklist_note(
                    f"{label}no approved expenses are recorded on its linked expense ledgers in {window} — "
                    f"nothing is billed for this head.")
                continue
            if taken > 0:
                self._checklist_note(
                    f"{label}₹{taken:,.2f} of the ₹{spent:,.2f} spent in {window} is already on bills that were "
                    f"issued; the other ₹{pool:,.2f} is shared over the flats being billed now.")
            amounts = allocate_exact(pool, weights)
            total_weight = sum((w for w in weights.values() if w > 0), ZERO)
            if not amounts:
                self.warnings.append(f"{label}there is no flat to share ₹{pool:,.2f} over — nothing is billed.")
                continue
            rate = pool / total_weight
            if self.whole_share:
                whole_w = sum((w for w in weights_all.values() if w > 0), ZERO)
                total_weight = whole_w
                rate = spent / whole_w
            self.allocations[charge.id] = AllocationResult(
                charge=charge, element_name=charge.element.name if charge.element else None,
                method=method_for(charge.basis), period_start=cycle.cycle_start, period_end=cycle.cycle_end,
                pool=pool, total_weight=total_weight, rate=rate, sources=list(sources),
                amounts=amounts, pending=pending)
        if spend.unlinked:
            names = ", ".join(f"{n} (₹{v:,.2f})" for n, v in sorted(spend.unlinked.items()))
            self._checklist_note(
                f"Approved expenses in the period on ledgers no maintenance element covers are not recovered by any "
                f"charge head: {names}.")

    def _zone_slots(self) -> Dict[UUID, Dict[UUID, int]]:
        """Slots each flat holds today, per parking zone: zone id -> {flat id: count}. A head tied to a zone (Tower
        Parking AMC, parking-meter electricity...) is billed only to these flats, once per slot held."""
        from app.modules.parking.models.parking import ParkingAllocation, ParkingSlot, AllocationStatus
        if not any(c.parking_zone_id for c in self.charges):
            return {}
        today = date.today()
        rows = self.db.query(ParkingSlot.zone_id, ParkingAllocation.flat_id).join(
            ParkingSlot, ParkingSlot.id == ParkingAllocation.slot_id).filter(
            ParkingAllocation.society_id == self.society_id,
            ParkingAllocation.status == AllocationStatus.ACTIVE,
            ParkingAllocation.flat_id.isnot(None),
            ParkingAllocation.is_active == True,                                    # noqa: E712
            ParkingAllocation.start_date <= today,
            or_(ParkingAllocation.end_date.is_(None), ParkingAllocation.end_date >= today),
        ).all()
        out: Dict[UUID, Dict[UUID, int]] = defaultdict(lambda: defaultdict(int))
        for zone_id, flat_id in rows:
            out[zone_id][flat_id] += 1
        return out

    def _zone_capacity(self) -> Dict[UUID, int]:
        """Every slot each zone with a zone-only head has, allotted or not: zone id -> count. A shared cost the society
        fixes for the zone (Tower AMC...) is divided over these, so each slot's share does not depend on how many
        slots happen to be allotted so far."""
        from app.modules.parking.models.parking import ParkingSlot
        zones = {c.parking_zone_id for c in self.charges if c.parking_zone_id}
        if not zones:
            return {}
        rows = (self.db.query(ParkingSlot.zone_id, func.count(ParkingSlot.id))
                .filter(ParkingSlot.society_id == self.society_id, ParkingSlot.zone_id.in_(zones))
                .group_by(ParkingSlot.zone_id).all())
        return {zone_id: int(n) for zone_id, n in rows}

    def _zone_divisor(self, charge: MaintenanceChargeConfig) -> int:
        """What a fixed zone cost is divided by: the zone's slots (never fewer than those held, in case a slot was
        allotted that is no longer on the zone's list)."""
        held = sum(self.zone_slots.get(charge.parking_zone_id, {}).values())
        return max(self.zone_capacity.get(charge.parking_zone_id, 0), held)

    def _zone_warnings(self) -> None:
        """Two things worth a look before generating bills for a zone with shared costs: slots nobody holds (their
        share is billed to no one) and a zone rate charged on top of the shared costs (which it usually already
        includes, so the tower would be paid for twice)."""
        from app.modules.parking.models.parking import ParkingZone
        zone_ids = {c.parking_zone_id for c in self.charges if c.parking_zone_id}
        if not zone_ids:
            return
        zones = {z.id: z for z in self.db.query(ParkingZone).filter(ParkingZone.id.in_(zone_ids))}
        for zone_id in sorted(zone_ids, key=str):
            zone = zones.get(zone_id)
            name = zone.name if zone is not None else "the parking zone"
            heads = [c.name for c in self.charges if c.parking_zone_id == zone_id]
            held = sum(self.zone_slots.get(zone_id, {}).values())
            capacity = self.zone_capacity.get(zone_id, 0)
            if capacity > held > 0:
                self.warnings.append(
                    f"{name}: {held} of its {capacity} slots are allotted to a flat. Fixed shared costs "
                    f"({', '.join(heads)}) are divided over all {capacity} slots, so the share of the other "
                    f"{capacity - held} is billed to no one until they are allotted.")
            if zone is not None and zone.monthly_rate and zone.monthly_rate > 0:
                self.warnings.append(
                    f"{name} has a monthly rate of ₹{zone.monthly_rate:,.2f} per slot and also the shared costs "
                    f"{', '.join(heads)}. If that rate already includes them, leave the zone rate empty in Parking "
                    f"billing, or the tower is charged twice.")

    def _slots_in_zone(self, charge: MaintenanceChargeConfig, flat: Flat) -> int:
        return self.zone_slots.get(charge.parking_zone_id, {}).get(flat.id, 0)

    def _flats_with_two_wheeler(self) -> set:
        """Flats with a registered, active two-wheeler (motorcycle, scooter, bicycle). With the head's two-wheeler
        rate set, such a flat pays it ONCE, whether or not the bike has a slot: only the flat's primary two-wheeler is allowed into the premises."""
        from app.models.vehicle import Vehicle
        rows = self.db.query(Vehicle.flat_id, Vehicle.vehicle_type).filter(
            Vehicle.society_id == self.society_id, Vehicle.is_active == True,       # noqa: E712
            Vehicle.flat_id.isnot(None)).all()
        return {fid for fid, vt in rows if getattr(vt, "value", vt) in TWO_WHEELER_TYPES}

    def _skip_bikes_of_rented_flats(self) -> None:
        """A let-out flat pays no two-wheeler charge, for a registered bike or an allotted bike slot. Its car slots are
        charged as for any flat."""
        for flat in self.flats:
            if flat.occupancy_status == OccupancyStatus.TENANT_OCCUPIED:
                self.two_wheeler_flats.discard(flat.id)
                if flat.id in self.parking:
                    self.parking[flat.id] = [x for x in self.parking[flat.id] if not x[1]]

    def _parking_by_flat(self) -> Dict[UUID, List[Tuple[Optional[int], bool]]]:
        """The slots each flat holds today, as (the slot's own monthly charge, held for a two-wheeler). A charge of
        None means the charge head's rate applies. A slot whose allotment hasn't begun or whose end date has passed
        isn't billed, even before the sweep that marks it expired has run. A four-wheeler slot with no charge of its
        own takes its zone's monthly rate when the zone has one; two-wheelers keep the head's two-wheeler rate. A slot is a two-wheeler's when the
        vehicle it was allotted to is a motorcycle, scooter or bicycle; with no vehicle on it, it is a car's."""
        from app.modules.parking.models.parking import ParkingAllocation, ParkingSlot, AllocationStatus
        today = date.today()
        rows = self.db.query(ParkingAllocation).options(
            joinedload(ParkingAllocation.vehicle),
            joinedload(ParkingAllocation.slot).joinedload(ParkingSlot.zone)).filter(
            ParkingAllocation.society_id == self.society_id,
            ParkingAllocation.status == AllocationStatus.ACTIVE,
            ParkingAllocation.flat_id.isnot(None),
            ParkingAllocation.is_active == True,
            ParkingAllocation.start_date <= today,
            or_(ParkingAllocation.end_date.is_(None), ParkingAllocation.end_date >= today),
        ).order_by(ParkingAllocation.start_date, ParkingAllocation.created_at, ParkingAllocation.id).all()
        by_flat: Dict[UUID, List[Tuple[Optional[int], bool]]] = defaultdict(list)
        for a in rows:
            vtype = getattr(a.vehicle.vehicle_type, "value", a.vehicle.vehicle_type) if a.vehicle else None
            is_tw = vtype in TWO_WHEELER_TYPES
            own = a.monthly_charge
            if own is None and not is_tw:
                # The slot's zone (Tower, Stack...) may carry its own rate for a four-wheeler slot.
                zone = a.slot.zone if a.slot else None
                own = zone.monthly_rate if zone is not None else None
            by_flat[a.flat_id].append((own, is_tw))
        return by_flat

    def _open_bills_by_flat(self, exclude_cycle_id: UUID, today: Optional[date] = None) -> Dict[UUID, List[MaintenanceBill]]:
        rows = self.db.query(MaintenanceBill).options(*self._history()).filter(
            MaintenanceBill.society_id == self.society_id,
            MaintenanceBill.is_active == True,
            MaintenanceBill.cycle_id != exclude_cycle_id,
            MaintenanceBill.bill_status.in_(INTEREST_BEARING),
            MaintenanceBill.outstanding > 0,
        ).all()
        by_flat: Dict[UUID, List[MaintenanceBill]] = defaultdict(list)
        for b in rows:
            by_flat[b.flat_id].append(b)
        if today is not None and self.charge_interest and self.settings.interest_rate_pct:
            for b in self._settled_late(exclude_cycle_id, today):
                by_flat[b.flat_id].append(b)
        return by_flat

    @staticmethod
    def _history() -> tuple:
        """What working out interest reads from each earlier bill, fetched for all of them together rather than one
        bill at a time (which made a preview slower with every unpaid month)."""
        return (selectinload(MaintenanceBill.line_items), selectinload(MaintenanceBill.receipts),
                selectinload(MaintenanceBill.credit_adjustments),
                selectinload(MaintenanceBill.allocations).selectinload(PaymentAllocation.payment))

    SETTLED_LOOKBACK_DAYS = 366

    def _settled_late(self, exclude_cycle_id: UUID, today: date) -> List[MaintenanceBill]:
        """Bills now fully paid whose interest for the days they were late has not been charged yet: paid after the flat's
        previous bill was made (a bill settled before that was already seen as paid by it, and is not charged back), with
        interest still owing for the days between its due date (+ grace) or where it was last billed, and the payment."""
        recent = today - timedelta(days=self.SETTLED_LOOKBACK_DAYS)
        rows = self.db.query(MaintenanceBill).options(*self._history()).filter(
            MaintenanceBill.society_id == self.society_id,
            MaintenanceBill.is_active == True,
            MaintenanceBill.cycle_id != exclude_cycle_id,
            MaintenanceBill.bill_status == BillStatus.PAID,
            MaintenanceBill.due_date >= recent,
        ).all()
        if not rows:
            return []
        previous: Dict[UUID, date] = {}
        for flat_id, made in self.db.query(MaintenanceBill.flat_id, func.max(MaintenanceBill.created_at)).filter(
                MaintenanceBill.society_id == self.society_id, MaintenanceBill.is_active == True,
                MaintenanceBill.cycle_id != exclude_cycle_id,
                MaintenanceBill.bill_status != BillStatus.CANCELLED).group_by(MaintenanceBill.flat_id):
            previous[flat_id] = made.date() if made else None
        grace = timedelta(days=self.settings.interest_grace_days or 0)
        out = []
        for b in rows:
            events = self._payment_events(b)
            if not events or not self._events_explain_payments(b, events):
                continue
            last_paid = events[-1][0]
            counted_to = b.arrears_interest_upto
            floor = counted_to or previous.get(b.flat_id)
            if floor is not None and last_paid <= floor:
                continue
            if last_paid <= max(b.due_date + grace, counted_to or date.min):
                continue                                                  # paid within the grace, or already counted
            out.append(b)
        return out

    def _billed_through(self, exclude_cycle_id: UUID) -> Dict[UUID, date]:
        """For each flat, the last day any of its (not cancelled) bills charged for."""
        rows = self.db.query(MaintenanceBill.flat_id, MaintenanceBill.period_end, BillingCycle.cycle_end).join(
            BillingCycle, BillingCycle.id == MaintenanceBill.cycle_id).filter(
            MaintenanceBill.society_id == self.society_id,
            MaintenanceBill.is_active == True,
            MaintenanceBill.bill_status != BillStatus.CANCELLED,
            MaintenanceBill.cycle_id != exclude_cycle_id,
        ).all()
        through: Dict[UUID, date] = {}
        for flat_id, period_end, cycle_end in rows:
            end = period_end or cycle_end
            if flat_id not in through or end > through[flat_id]:
                through[flat_id] = end
        return through

    def _period_for(self, flat: Flat, cycle: BillingCycle, through: Dict[UUID, date]) -> Optional[tuple]:
        """(from, to, months) the flat's bill covers, or None when there is nothing to charge it for in this cycle.
        Without a billing start date every flat is charged for the cycle itself."""
        begin = self.settings.billing_start_date
        if begin is None:
            return cycle.cycle_start, cycle.cycle_end, Decimal(cycle_months(cycle))
        if flat.id in through:
            start = through[flat.id] + timedelta(days=1)                 # carry on from the last bill
        else:
            start = max(begin, flat.possession_date or begin)             # a first bill: possession, but not before `begin`
        if start > cycle.cycle_end:
            return None
        months = months_to_bill(start, cycle)
        return (start, cycle.cycle_end, months) if months > 0 else None

    # ── Charge heads ─────────────────────────────────────────────────────────

    def _charge_lines(self, charge: MaintenanceChargeConfig, flat: Flat, months: Decimal,
                      service_base: Optional[Decimal] = None) -> List[Tuple[str, Decimal]]:
        """The (description, amount) lines a charge head puts on a flat's bill: one, except that a parking head with
        a two-wheeler rate bills a flat's cars and two-wheelers on lines of their own. A period-expense head bills the
        flat's exact share of its pool (nothing when the flat carries none)."""
        if is_period_head(charge):
            alloc = self.allocations.get(charge.id)
            return [(charge.name, alloc.amounts.get(flat.id, ZERO))] if alloc else []
        if charge.parking_zone_id:
            return [(charge.name, money(self._zone_amount(charge, flat, months)))]
        if charge.basis == ChargeBasis.SERVICE_CHARGE_PCT:
            # % of the flat's service-charge lines already on this bill (those are for the months billed)
            return [(charge.name, money((service_base or ZERO) * (charge.default_amount or ZERO) / 100))]
        if (charge.basis == ChargeBasis.PARKING and charge.two_wheeler_rate is not None
                and (any(is_tw for _own, is_tw in self.parking.get(flat.id, []))
                     or flat.id in self.two_wheeler_flats)):
            cars, two_wheelers = self._parking_split(charge, flat)
            return [(f"{charge.name} — cars", money(cars * months)),
                    (f"{charge.name} — two-wheelers", money(two_wheelers * months))]
        return [(charge.name, money(self._charge_amount(charge, flat, months)))]

    def _zone_amount(self, charge: MaintenanceChargeConfig, flat: Flat, months: Decimal) -> Decimal:
        """A zone-only head (not billed from the period's actual expenses): per slot the flat holds in the zone. Fixed:
        the rate per slot per month. Equal budget: the annual budget over every slot the zone has (so a slot's share does
        not grow when few slots are allotted); a flat pays one share per slot it holds."""
        slots = self._slots_in_zone(charge, flat)
        if not slots:
            return ZERO
        rate = self._auto_rate.get(charge.id, charge.default_amount or ZERO)
        if (charge.basis or ChargeBasis.FIXED) == ChargeBasis.BUDGET_EQUAL:
            total = self._zone_divisor(charge)
            return rate * slots / total / 12 * months if total else ZERO
        return rate * slots * months

    def source_of(self, charge: MaintenanceChargeConfig) -> str:
        """Where a head's amount comes from: "actual" (the cycle's own approved expenses), "average" (the recent spend,
        as a yearly budget) or "typed" (the rate stored on the head, which is also the fallback when a head set to
        follow the books finds no spend)."""
        if is_period_head(charge):
            return "actual"
        return "average" if charge.id in self._auto_rate else "typed"

    def _calc_note(self, charge: MaintenanceChargeConfig, flat: Flat, months: Decimal, description: str,
                   service_base: Optional[Decimal] = None) -> str:
        """One line saying how this charge head's amount for this flat is worked out, from the head's own settings
        (basis, rate, element) and the flat's area / slots. It mirrors _charge_lines / _charge_amount."""
        area = Decimal(str(flat.area_sqft)) if flat.area_sqft else ZERO
        basis = charge.basis or ChargeBasis.FIXED
        rate = self._auto_rate.get(charge.id, charge.default_amount or ZERO)
        mo = _mo(months)
        if is_period_head(charge):
            alloc = self.allocations.get(charge.id)
            if alloc is None:
                return ""
            span = f"{alloc.period_start:%d %b} – {alloc.period_end:%d %b %Y}"
            if charge.parking_zone_id:
                slots = self._slots_in_zone(charge, flat)
                return (f"Actual expenses {_rs(alloc.pool)} ({span}) shared equally per slot: "
                        f"{_rs(alloc.rate)} × {slots} slot{'s' if slots != 1 else ''}")
            if alloc.method == "area":
                return f"Actual expenses {_rs(alloc.pool)} ({span}) shared by area: {_n(area, 2)} sq ft × {_rs(alloc.rate)}/sq ft"
            return f"Actual expenses {_rs(alloc.pool)} ({span}) shared equally: {_rs(alloc.rate)} per flat"
        trailing = (f"Average spend of the last {charge.expense_months or 12} months, as a yearly budget {_rs(rate)}: "
                    if charge.id in self._auto_rate else "")
        if charge.parking_zone_id:
            slots = self._slots_in_zone(charge, flat)
            plural = f"{slots} slot{'s' if slots != 1 else ''}"
            if basis == ChargeBasis.BUDGET_EQUAL:
                total = self._zone_divisor(charge)
                return f"{trailing}Yearly budget {_rs(rate)} ÷ {total} slots in the zone ÷ 12 × {plural} × {mo}"
            return f"{trailing}{_rs(rate)} per slot per month × {plural} × {mo}"
        if basis == ChargeBasis.SERVICE_CHARGE_PCT:
            return f"{_n(charge.default_amount or ZERO)}% of this flat's service charges {_rs(service_base or ZERO)}"
        if basis == ChargeBasis.FIXED:
            return f"{trailing}{_rs(rate)} per flat per month × {mo}"
        if basis == ChargeBasis.PER_SQFT:
            return f"{trailing}{_rs(rate)} per sq ft per month × {_n(area, 2)} sq ft × {mo}"
        if basis == ChargeBasis.CONSTRUCTION_COST_PCT:
            cost = self.settings.construction_cost_per_sqft
            return (f"{_n(rate)}% a year of construction cost ({_n(area, 2)} sq ft × {_rs(cost or ZERO)}) ÷ 12 × {mo}")
        if basis == ChargeBasis.BUDGET_EQUAL:
            return f"{trailing}Yearly budget {_rs(rate)} ÷ {len(self.flats)} flats ÷ 12 × {mo}"
        if basis == ChargeBasis.BUDGET_AREA:
            return (f"{trailing}Yearly budget {_rs(rate)} × ({_n(area, 2)} of {_n(self.total_area, 2)} sq ft) ÷ 12 × {mo}")
        if basis == ChargeBasis.PARKING:
            tw_rate = charge.two_wheeler_rate if charge.two_wheeler_rate is not None else rate
            slots = self.parking.get(flat.id, [])
            if description.endswith("two-wheelers"):
                bikes = [x for x in slots if x[1]]
                if bikes:
                    extra = " (one bike is charged per flat)" if len(bikes) > 1 else ""
                    return f"1 bike slot at {_rs(tw_rate)} (or the slot's own charge){extra} × {mo}"
                return f"Bike {_rs(tw_rate)} per month, once per flat (one bike allowed) × {mo}"
            seen_bike, cars = False, []
            for x in slots:                                   # the same slots _parking_split bills: one bike per flat
                if x[1]:
                    if seen_bike:
                        continue
                    seen_bike = True
                if not (x[1] and charge.two_wheeler_rate is not None):
                    cars.append(x)
            # What each slot is really charged: its own charge, else its zone's rate, else the head's rate.
            each = sorted({(Decimal(x[0]) if x[0] is not None else (tw_rate if x[1] else rate)) for x in cars})
            at = " / ".join(_rs(a) for a in each)
            return (f"{len(cars)} slot{'s' if len(cars) != 1 else ''} at {at} per month "
                    f"(the slot's own charge, else its zone's rate, else the head's {_rs(rate)}) × {mo}")
        return ""

    def _charge_amount(self, charge: MaintenanceChargeConfig, flat: Flat, months: Decimal) -> Decimal:
        rate = self._auto_rate.get(charge.id, charge.default_amount or ZERO)
        area = Decimal(str(flat.area_sqft)) if flat.area_sqft else ZERO
        basis = charge.basis or ChargeBasis.FIXED

        if basis == ChargeBasis.FIXED:
            return rate * months
        if basis == ChargeBasis.PER_SQFT:
            return rate * area * months
        if basis == ChargeBasis.CONSTRUCTION_COST_PCT:
            cost = self.settings.construction_cost_per_sqft
            if not cost:
                return ZERO
            return area * cost * rate / 100 / 12 * months
        if basis == ChargeBasis.BUDGET_EQUAL:
            return rate / len(self.flats) / 12 * months if self.flats else ZERO
        if basis == ChargeBasis.BUDGET_AREA:
            return rate * area / self.total_area / 12 * months if self.total_area else ZERO
        if basis == ChargeBasis.PARKING:
            cars, two_wheelers = self._parking_split(charge, flat)
            return (cars + two_wheelers) * months
        return ZERO

    def _parking_split(self, charge: MaintenanceChargeConfig, flat: Flat) -> Tuple[Decimal, Decimal]:
        """A flat's parking per month, as (cars, two-wheelers). A slot's own charge wins; otherwise a two-wheeler
        pays the head's two-wheeler rate when it has one, and every other slot the head's rate. Only ONE bike is charged
        per flat (the first one allotted), however many bike slots or registered bikes it has. A slot with no vehicle on
        it is a four-wheeler's: the owner pays the car rate whether or not they own a car. A flat with a registered
        two-wheeler but none on an allotted slot pays the two-wheeler rate once."""
        rate = self._auto_rate.get(charge.id, charge.default_amount or ZERO)
        tw_rate = charge.two_wheeler_rate if charge.two_wheeler_rate is not None else rate
        cars = two_wheelers = ZERO
        bike_charged = False
        for own, is_two_wheeler in self.parking.get(flat.id, []):
            if is_two_wheeler:
                if bike_charged:
                    continue            # one bike per flat: a flat that holds more bike slots pays for the first only
                bike_charged = True
            amount = Decimal(own) if own is not None else (tw_rate if is_two_wheeler else rate)
            if is_two_wheeler and charge.two_wheeler_rate is not None:
                two_wheelers += amount
            else:
                cars += amount
        if (charge.two_wheeler_rate is not None and flat.id in self.two_wheeler_flats
                and not any(is_tw for _own, is_tw in self.parking.get(flat.id, []))):
            # A registered two-wheeler with no slot of its own: the fixed two-wheeler rate, once per flat. A flat whose
            # two-wheeler already holds an allotted slot is charged through that slot above, never twice.
            two_wheelers += charge.two_wheeler_rate
        return cars, two_wheelers

    def _collect_warnings(self, flats_skipped: int) -> None:
        bases = {c.basis for c in self.charges}
        area_based = bases & {ChargeBasis.PER_SQFT, ChargeBasis.CONSTRUCTION_COST_PCT, ChargeBasis.BUDGET_AREA}
        missing_area = sum(1 for f in self.flats if not f.area_sqft)
        if area_based and missing_area:
            self.warnings.append(
                f"{missing_area} flat(s) have no area set — area-based charges are ₹0 for them.")
        if ChargeBasis.CONSTRUCTION_COST_PCT in bases and not self.settings.construction_cost_per_sqft:
            names = ", ".join(c.name for c in self.charges if c.basis == ChargeBasis.CONSTRUCTION_COST_PCT)
            self.warnings.append(
                f"Set the construction cost per sq ft in Rules — {names} can't be calculated without it.")
        for c in self.charges:
            if c.parking_zone_id and not is_period_head(c) and not self.zone_slots.get(c.parking_zone_id):
                self.warnings.append(f"{c.name}: no flat holds a slot in its parking zone — nothing is billed for this head.")
        self._zone_warnings()
        if flats_skipped:
            self.warnings.append(f"{flats_skipped} flat(s) have nothing to bill and will be skipped.")

    # ── Main entry point ─────────────────────────────────────────────────────

    def calculate(self, cycle: BillingCycle, bill_date: date) -> List[FlatBillDraft]:
        s = self.settings
        self._apply_effective_dates(cycle)
        self._apply_expense_budgets(bill_date)
        open_bills = self._open_bills_by_flat(cycle.id, bill_date)
        through = self._billed_through(cycle.id) if s.billing_start_date else {}
        drafts: List[FlatBillDraft] = []
        skipped = 0
        catch_up = not_yet = 0

        periods: Dict[UUID, Tuple[date, date, Decimal]] = {}
        for flat in self.flats:
            period = self._period_for(flat, cycle, through)
            if period is not None:
                periods[flat.id] = period
        self._apply_period_allocations(cycle, periods)

        for flat in self.flats:
            if flat.id in self.skip_flats:
                continue
            period = periods.get(flat.id)
            if period is None:
                not_yet += 1
                continue
            start, end, months = period
            if months > Decimal(cycle_months(cycle)):
                catch_up += 1
            draft = FlatBillDraft(flat=flat, period_start=start, period_end=end, months=months)

            # The heads that are a % of the flat's service-charge lines come last: they need those lines.
            ordered = ([c for c in self.charges if c.basis != ChargeBasis.SERVICE_CHARGE_PCT]
                       + [c for c in self.charges if c.basis == ChargeBasis.SERVICE_CHARGE_PCT])
            service_base = None
            for charge in ordered:
                if charge.basis == ChargeBasis.SERVICE_CHARGE_PCT:
                    if service_base is None:
                        service_base = sum((l.amount for l in draft.lines if l.is_service), ZERO)
                lines = self._charge_lines(charge, flat, months, service_base)
                for description, amount in lines:
                    if amount <= 0:
                        continue
                    line = LineDraft(
                        charge_type=charge.charge_type, description=description, amount=amount,
                        gst_applicable=charge.gst_applicable, is_service=charge.is_service_charge,
                        allocation_charge_id=charge.id if charge.id in self.allocations else None,
                        calc=self._calc_note(charge, flat, months, description, service_base),
                        source=self.source_of(charge),
                        charge_config_id=charge.id, credit_ledger_id=self._head_credit(charge),
                    )
                    if not s.gst_enabled and charge.tax_percent:
                        line.tax_percent = charge.tax_percent
                        line.tax_amount = money(amount * charge.tax_percent / 100)
                    draft.lines.append(line)

            if s.non_occupancy_pct and flat.occupancy_status == OccupancyStatus.TENANT_OCCUPIED:
                service_total = sum((l.amount for l in draft.lines if l.is_service), ZERO)
                noc = money(service_total * s.non_occupancy_pct / 100)
                if noc > 0:
                    draft.lines.append(LineDraft(
                        charge_type=ChargeType.OTHER,
                        description=f"Non-occupancy charges ({s.non_occupancy_pct.normalize():f}% of service charges)",
                        amount=noc, gst_applicable=True,
                        calc=f"{_n(s.non_occupancy_pct)}% of this flat's service charges {_rs(service_total)} (flat is let out)",
                    ))

            for fc in self.flat_charges.get(flat.id, []):
                if self._applies(fc, cycle):
                    is_fine = fc.kind == FlatChargeKind.FINE
                    draft.lines.append(LineDraft(
                        charge_type=ChargeType.PENALTY if is_fine else (fc.charge_type or ChargeType.OTHER),
                        description=f"Fine — {fc.title}" if is_fine else fc.title,
                        amount=money(fc.amount), gst_applicable=bool(fc.gst_applicable) and not is_fine,
                        flat_charge_id=fc.id, recurring=bool(fc.recurring),
                        credit_ledger_id=self._flat_charge_credit(fc),
                    ))

            if s.gst_enabled:
                taxable = sum((l.amount for l in draft.lines if l.gst_applicable), ZERO)
                if taxable / months > s.gst_threshold_monthly:
                    for l in draft.lines:
                        if l.gst_applicable:
                            l.tax_percent = s.gst_rate_pct
                            l.tax_amount = money(l.amount * s.gst_rate_pct / 100)

            self._add_arrears(draft, open_bills.get(flat.id, []), bill_date, self.waivers.get(flat.id, []))
            if s.round_up_step:                  # up to the next 50 wins over the nearest rupee
                draft.round_off = round_up_to_step(draft.subtotal + draft.tax, s.round_up_step)
            elif s.round_to_rupee:
                draft.round_off = round_to_rupee(draft.subtotal + draft.tax)

            if draft.total > 0:
                drafts.append(draft)
            else:
                skipped += 1

        self._collect_warnings(skipped)
        if catch_up:
            self.warnings.append(
                f"{catch_up} flat(s) are charged for more than this cycle — from their possession date or the end of "
                f"their last bill (billing starts on {s.billing_start_date:%d %b %Y}).")
        if not_yet:
            self.warnings.append(
                f"{not_yet} flat(s) are not billed in this cycle: possession is after it, or an earlier bill already "
                f"covers it.")
        return drafts

    @staticmethod
    def _applies(fc: FlatCharge, cycle: BillingCycle) -> bool:
        """A one-off goes on the first bill from its effective date; a recurring
        one on every bill whose cycle falls between its effective and end dates."""
        if fc.effective_date > cycle.cycle_end:
            return False
        if fc.recurring and fc.end_date and fc.end_date < cycle.cycle_start:
            return False
        return True

    @staticmethod
    def _payment_events(b: MaintenanceBill) -> List[Tuple[date, Decimal]]:
        """(date received, amount) of every payment that stands against the bill: receipts not reversed and recorded
        payments set off against it. Oldest first."""
        events = [(r.payment_date, money(r.amount)) for r in b.receipts if not r.is_reversed]
        events += [(a.payment.payment_date, money(a.amount)) for a in b.allocations
                   if a.released_at is None and a.payment is not None and a.payment.is_active
                   and a.payment.status != ReconciliationStatus.REJECTED]
        # a credit note lowers what the interest runs on from the day it was set off
        events += [(c.adjusted_on, money(c.amount)) for c in b.credit_adjustments if c.reversed_at is None]
        return sorted(events)

    @staticmethod
    def _events_explain_payments(b: MaintenanceBill, events: List[Tuple[date, Decimal]]) -> bool:
        """True when the dated payments add up to what the bill shows as paid. Where something else settled part of it (an
        adjustment with no payment date), the days cannot be worked out, and the bill's balance is used as it stands."""
        paid = money(b.total_amount) - money(b.outstanding)
        return abs(sum((a for _, a in events), ZERO) - paid) <= CENT

    def _bill_interest(self, b: MaintenanceBill, start: date, end: date, waivers: List[InterestWaiver]):
        """(interest before rounding, rate-days over the interest-bearing days, how many such days, whether a waiver
        touched them) for one earlier bill from `start` up to `end`. The principal falls as payments come in, each from the
        day it was received; interest billed on the earlier bill is never itself charged interest."""
        billed_interest = sum((li.total for li in b.line_items if li.charge_type == ChargeType.PENALTY), ZERO)
        events = self._payment_events(b)
        if not self._events_explain_payments(b, events):
            principal = max(ZERO, money(b.outstanding) - billed_interest)
            if principal <= 0 or b.bill_status == BillStatus.PAID:
                return ZERO, ZERO, 0, False
            rate_days, touched = self._rate_days(start, end, waivers)
            return principal * rate_days / 100 / 365, rate_days, (end - start).days, touched
        base = max(ZERO, money(b.total_amount) - billed_interest)
        cuts = sorted({start, end} | {d for d, _ in events if start < d < end})
        raw = rate_days_total = ZERO
        bearing, touched_any = 0, False
        for a, z in zip(cuts, cuts[1:]):
            principal = max(ZERO, base - sum((amt for d, amt in events if d <= a), ZERO))
            if principal <= 0:
                continue
            rate_days, touched = self._rate_days(a, z, waivers)
            raw += principal * rate_days / 100 / 365
            rate_days_total += rate_days
            bearing += (z - a).days
            touched_any = touched_any or touched
        return raw, rate_days_total, bearing, touched_any

    def _rate_days(self, start: date, end: date, waivers: List[InterestWaiver]) -> Tuple[Decimal, bool]:
        """Rate-days (the % p.a. summed over each day) for the days start..end-1, with each day at the society's
        rate unless a waiver covers it: no interest for `waive`, the waiver's own rate for `rate`. Also says
        whether any waiver touched these days."""
        base = self.settings.interest_rate_pct
        if not waivers:
            return base * (end - start).days, False
        cuts = {start, end}
        for w in waivers:
            for d in (w.from_date, w.to_date + timedelta(days=1) if w.to_date else None):
                if d is not None and start < d < end:
                    cuts.add(d)
        points = sorted(cuts)
        total, touched = ZERO, False
        for a, b in zip(points, points[1:]):
            rule = next((w for w in waivers if w.covers(a)), None)
            if rule is None:
                rate = base
            else:
                touched = True
                rate = ZERO if rule.mode == "waive" else Decimal(rule.rate_pct or 0)
            total += rate * (b - a).days
        return total, touched

    def _add_arrears(self, draft: FlatBillDraft, earlier: List[MaintenanceBill], bill_date: date,
                     waivers: Optional[List[InterestWaiver]] = None) -> None:
        s = self.settings
        draft.previous_dues = money(sum((b.outstanding for b in earlier), ZERO))
        if not s.interest_rate_pct or not self.charge_interest:
            return
        interest = ZERO
        working: List[dict] = []
        for b in earlier:
            start = b.due_date + timedelta(days=s.interest_grace_days or 0)
            if b.arrears_interest_upto and b.arrears_interest_upto > start:
                start = b.arrears_interest_upto
            if (bill_date - start).days <= 0:
                continue
            # Interest is simple: charge it on the unpaid principal only, never on interest billed earlier, and only for
            # the days each part was unpaid.
            raw, rate_days, bearing, touched = self._bill_interest(b, start, bill_date, waivers or [])
            if bearing <= 0:
                continue
            draft.interest_adjusted = draft.interest_adjusted or touched
            interest += raw
            draft.interest_bills.append(b)       # its days are counted, even when a waiver left them free of interest
            shown = raw * 100 * 365 / rate_days if rate_days else max(ZERO, money(b.outstanding))
            working.append({
                "bill": b.invoice_number, "principal": str(money(shown)),
                "from": start.isoformat(), "to": bill_date.isoformat(), "days": bearing,
                "rate": str((rate_days / bearing).quantize(Decimal("0.01"))), "raw": raw,
            })
        interest = money(interest)
        draft.interest_working = _split_interest(working, interest)
        if interest > 0:
            draft.lines.append(LineDraft(
                charge_type=ChargeType.PENALTY,
                description=f"Interest on arrears @ {s.interest_rate_pct.normalize():f}% p.a."
                            + (" (adjusted as approved by the committee)" if draft.interest_adjusted else ""),
                amount=interest,
            ))
