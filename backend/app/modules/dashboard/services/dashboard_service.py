"""One call for the society dashboard: money, collection trend, occupancy and
what needs the office's attention. Everything is read from the existing
modules; nothing is stored here.

Each block is computed on its own and falls back to `None` (or an empty list)
if it fails, so one broken report never blanks the whole dashboard. A block that
failed is named in the response's `errors` list, so the app can say "could not
load" instead of showing the fallback as if it were a real empty result.
"""
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Callable, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.agreement_tracker import AgreementStatus, AgreementTracker
from app.models.flat import Flat, OccupancyStatus
from app.models.password_reset_request import PasswordResetRequest, PasswordResetStatus
from app.models.resident import Resident
from app.models.resident_edit_request import ResidentEditRequest, ResidentEditRequestStatus
from app.models.resident_family_request import PENDING as FAMILY_PENDING, ResidentFamilyRequest
from app.models.society import Society
from app.models.wing import Wing
from app.modules.accounts.services.accounts_service import AccountsService, dr_cr
from app.modules.accounts.services.recurring_expenses import RecurringExpenseService
from app.modules.amenity.models.amenity import AmenityBooking, BookingStatus
from app.modules.billing.models.billing import BillStatus, BillingCycle, MaintenanceBill
from app.modules.billing.services.defaulters import MemberDues, months_before
from app.modules.complaint.models.complaint import OPEN_STATUSES, Complaint
from app.modules.inventory.services.inventory_service import InventoryService
from app.modules.staff.models.staff import LeaveStatus, Staff, StaffAttendance, StaffLeave
from app.modules.vendor.models.vendor import VendorInvoice
from app.modules.visitor.models.visitor import Visitor, VisitorStatus
from app.utils.local_time import local_today, to_local, utc_naive, zone

logger = logging.getLogger(__name__)

ZERO = Decimal(0)
# A flat is a defaulter when part of its dues has been outstanding longer than this many months after the due date.
# It is the Defaulters screen's own default, so the dashboard and that screen show the same flats.
DEFAULT_MONTHS = 3
# The selector lists this many cycles, newest first; the trend chart shows the picked cycle and the five before it.
MAX_CYCLES = 36
TREND_CYCLES = 6


def _money(v) -> str:
    return str(Decimal(v or 0))


# The optional service each "needs attention" item belongs to (items not listed are core).
ATTENTION_SERVICE = {
    "vendor_bills_overdue": "vendors", "recurring_due": "accounts",
    "complaints_old": "complaints", "complaints_open": "complaints", "amenity_requests": "amenities",
    "punch_approvals": "staff", "leave_requests": "staff", "low_stock": "inventory",
}


class DashboardService:
    def __init__(self, db: Session):
        self.db = db
        self.errors: list = []      # names of the blocks that failed in this call
        self._dues_cache: dict = {}

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _block(self, name: str, fn: Callable, default=None):
        try:
            return fn()
        except Exception:  # noqa: BLE001 - one block failing must not blank the page
            logger.exception("[dashboard] %s failed", name)
            self.db.rollback()
            self.errors.append(name)
            return default

    def _member_dues(self, society_id: UUID, today: date) -> list:
        """Every flat with dues, once per call: the money card and the defaulters row both read it."""
        key = (society_id, today)
        if key not in self._dues_cache:
            self._dues_cache[key] = MemberDues(self.db).flats(society_id, today, light=True)
        return self._dues_cache[key]

    def _flats(self, society_id: UUID):
        return (self.db.query(Flat).join(Wing, Flat.wing_id == Wing.id)
                .filter(Wing.society_id == society_id, Flat.is_active == True))

    # ── Blocks ───────────────────────────────────────────────────────────────

    # ── Billing cycles: which one the dashboard is about ──────────────────────

    def _cycle_list(self, society_id: UUID) -> list:
        """The society's billing cycles, newest first (at most MAX_CYCLES), for the dashboard's selector."""
        return (self.db.query(BillingCycle)
                .filter(BillingCycle.society_id == society_id, BillingCycle.is_active == True)  # noqa: E712
                .order_by(BillingCycle.cycle_start.desc(), BillingCycle.created_at.desc()).limit(MAX_CYCLES).all())

    @staticmethod
    def current_cycle(cycles: list, today: date):
        """The cycle that is on today (starts on or before it and has not ended; the newest if several), else the
        newest that has already started, else the newest. `cycles` is newest first."""
        for c in cycles:
            if c.cycle_start <= today <= c.cycle_end:
                return c
        for c in cycles:
            if c.cycle_start <= today:
                return c
        return cycles[0] if cycles else None

    def _find_cycle(self, society_id: UUID, cycle_id: UUID) -> BillingCycle:
        cycle = (self.db.query(BillingCycle)
                 .filter(BillingCycle.id == cycle_id, BillingCycle.society_id == society_id,
                         BillingCycle.is_active == True).first())  # noqa: E712
        if cycle is None:
            raise HTTPException(404, "Billing cycle not found")
        return cycle

    # ── Blocks that follow the selected cycle ────────────────────────────────

    def _cycle_figures(self, society_id: UUID, cycles: list, today: date) -> dict:
        """The figures `_collection` shows for each of these cycles, added up by the database in one query instead of
        building every bill of every cycle as an object. Same rules as the Billing screen's cycle totals (`_cycle_out`):
        a live bill is active and not cancelled; an issued one is live and past "made, not yet sent"; paid means
        nothing left to pay on an issued bill; overdue is judged on the balance and the due date."""
        from sqlalchemy import Integer, case
        live = (MaintenanceBill.is_active == True) & (MaintenanceBill.bill_status != BillStatus.CANCELLED)  # noqa: E712
        issued = live & (MaintenanceBill.bill_status != BillStatus.GENERATED)
        overdue = (live & (MaintenanceBill.outstanding > 0) & (MaintenanceBill.due_date < today)
                   & MaintenanceBill.bill_status.notin_((BillStatus.PAID, BillStatus.GENERATED)))

        def n(cond):
            return func.coalesce(func.sum(case((cond, 1), else_=0)), 0)

        def money_sum(col):
            return func.coalesce(func.sum(case((issued, col), else_=0)), 0)
        rows = (self.db.query(MaintenanceBill.cycle_id, money_sum(MaintenanceBill.total_amount),
                              money_sum(MaintenanceBill.paid_amount), money_sum(MaintenanceBill.outstanding),
                              n(issued), n(live & (MaintenanceBill.bill_status == BillStatus.GENERATED)),
                              n(issued & (MaintenanceBill.outstanding <= 0)), n(overdue))
                .filter(MaintenanceBill.society_id == society_id, MaintenanceBill.cycle_id.in_([c.id for c in cycles]))
                .group_by(MaintenanceBill.cycle_id).all())
        by_id = {r[0]: r for r in rows}
        cents = Decimal("0.01")
        out = {}
        for c in cycles:
            r = by_id.get(c.id)
            billed, collected, outstanding = ((Decimal(str(r[i])).quantize(cents) if r else Decimal("0.00")) for i in (1, 2, 3))
            out[c.id] = {
                "name": c.name, "due_date": c.due_date.isoformat(),
                "issued_billed": str(billed), "issued_collected": str(collected), "issued_outstanding": str(outstanding),
                "issued_count": int(r[4]) if r else 0, "generated_count": int(r[5]) if r else 0,
                "paid_count": int(r[6]) if r else 0, "overdue_count": int(r[7]) if r else 0,
            }
        return out

    def _collection(self, society_id: UUID, today: date, cycle: Optional[BillingCycle]) -> Optional[dict]:
        if cycle is None:
            return None
        # The picked cycle and the five before it, oldest first for the chart.
        earlier = (self.db.query(BillingCycle)
                   .filter(BillingCycle.society_id == society_id, BillingCycle.is_active == True,  # noqa: E712
                           BillingCycle.cycle_start <= cycle.cycle_start)
                   .order_by(BillingCycle.cycle_start.desc(), BillingCycle.created_at.desc()).limit(TREND_CYCLES).all())
        if all(c.id != cycle.id for c in earlier):
            earlier = [cycle] + earlier[:TREND_CYCLES - 1]
        rows = self._cycle_figures(society_id, earlier, today)
        latest = rows[cycle.id]
        # Issued bills only: bills made but not yet sent to residents are not owed by anyone, so they are neither
        # "billed" nor "outstanding". How many are waiting to be issued is said alongside (`draft_bills`).
        billed, collected = Decimal(latest["issued_billed"]), Decimal(latest["issued_collected"])
        return {
            "cycle_id": str(cycle.id),
            "cycle_name": latest["name"],
            "due_date": latest["due_date"],
            "billed": _money(billed),
            "collected": _money(collected),
            "outstanding": latest["issued_outstanding"],
            # Whole percent, rounded down: 99.6% collected must not read "100%" while money is still outstanding.
            "percent": (100 if collected >= billed else int(collected / billed * 100)) if billed > 0 else 0,
            "bills": latest["issued_count"],
            "draft_bills": latest["generated_count"],
            "paid_bills": latest["paid_count"],
            "overdue_bills": latest["overdue_count"],
            "trend": [{"name": rows[c.id]["name"], "billed": rows[c.id]["issued_billed"],
                       "collected": rows[c.id]["issued_collected"]} for c in reversed(earlier)],
        }

    def _flat_map(self, society_id: UUID, cycle: Optional[BillingCycle]) -> Optional[dict]:
        """How the society's flats stand on the selected cycle's own bill, as counts only: paid, part paid, unpaid,
        made but not yet issued, or no bill. A flat's status is judged on that cycle's bill and its balance (payments
        and advance adjustments already taken off), as recorded now; older months a flat still owes are the
        Defaulters list's job and the dashboard's "needs attention". No flat is listed: the dashboard shows charts
        only, and flat-level bills are in Maintenance Billing."""
        if cycle is None:
            return None
        rows = (self.db.query(MaintenanceBill.flat_id, MaintenanceBill.bill_status, MaintenanceBill.outstanding,
                              MaintenanceBill.paid_amount)
                .join(Flat, Flat.id == MaintenanceBill.flat_id).join(Wing, Flat.wing_id == Wing.id)
                .filter(MaintenanceBill.cycle_id == cycle.id, MaintenanceBill.is_active == True,  # noqa: E712
                        MaintenanceBill.bill_status != BillStatus.CANCELLED,
                        Wing.society_id == society_id, Flat.is_active == True).all())  # noqa: E712
        bills = {r[0]: r for r in rows}                      # one bill a flat

        def status_of(r) -> str:
            _, status, outstanding, paid = r
            if status in (BillStatus.DRAFT, BillStatus.GENERATED):
                return "not_issued"                 # made, not yet sent to the resident
            if (outstanding or 0) > 0:
                return "partial" if (paid or 0) > 0 else "unpaid"
            return "paid"                           # nothing left to pay, whatever the status says

        counts = {"paid": 0, "partial": 0, "unpaid": 0, "not_issued": 0, "none": 0}
        for r in bills.values():
            counts[status_of(r)] += 1
        counts["none"] = max(self._flats(society_id).count() - len(bills), 0)
        return {"cycle_id": str(cycle.id), "cycle_name": cycle.name, "counts": counts}

    def _money_block(self, society_id: UUID) -> Optional[dict]:
        s = AccountsService(self.db).summary(society_id)
        # Members' dues is the books' Members' Dues balance, exactly as the Accounts page shows it: an amount and which
        # side it is on (Cr is a net advance received). The Defaulters list is the unpaid bills aged, a different thing.
        dues = dr_cr(s["members_dues"])
        return {
            "cash": _money(s["cash"]), "bank": _money(s["bank"]),
            "members_dues": dues["amount"], "members_dues_type": dues["type"], "creditors": _money(s["creditors"]),
            "fy": s["fy"], "fy_income": _money(s["fy_income"]), "fy_expense": _money(s["fy_expense"]),
        }

    def _occupancy(self, society_id: UUID) -> dict:
        total = self._flats(society_id).count()
        occupied = (self._flats(society_id).filter(Flat.occupancy_status.isnot(None),
                                                   Flat.occupancy_status != OccupancyStatus.VACANT).count())
        residents = (self.db.query(func.count(Resident.id))
                     .join(Flat, Resident.flat_id == Flat.id).join(Wing, Flat.wing_id == Wing.id)
                     .filter(Wing.society_id == society_id, Resident.is_active == True).scalar()) or 0
        return {"flats": total, "occupied": occupied, "vacant": total - occupied, "residents": int(residents)}

    def _today(self, society_id: UUID, tz) -> dict:
        start = utc_naive(datetime.combine(local_today(tz), datetime.min.time(), tzinfo=tz))
        base = self.db.query(func.count(Visitor.id)).filter(Visitor.society_id == society_id)
        return {
            "visitors_today": int(base.filter(Visitor.created_at >= start).scalar() or 0),
            "visitors_inside": int(base.filter(Visitor.status == VisitorStatus.CHECKED_IN).scalar() or 0),
        }

    def _staff(self, society_id: UUID) -> dict:
        """Active staff, all of them (the staff list screen pages its rows, so counting its first page would stop at 50)."""
        n = (self.db.query(func.count(Staff.id))
             .filter(Staff.society_id == society_id, Staff.is_active == True).scalar())  # noqa: E712
        return {"active": int(n or 0)}

    def _gate_today(self, society_id: UUID, tz) -> dict:
        """What the gate needs: visitors logged today, how many were let in today, and who is inside now."""
        start = utc_naive(datetime.combine(local_today(tz), datetime.min.time(), tzinfo=tz))
        base = self.db.query(func.count(Visitor.id)).filter(Visitor.society_id == society_id)
        return {
            "visitors_today": int(base.filter(Visitor.created_at >= start).scalar() or 0),
            "checked_in_today": int(base.filter(Visitor.checked_in_at >= start).scalar() or 0),
            "visitors_inside": int(base.filter(Visitor.status == VisitorStatus.CHECKED_IN).scalar() or 0),
        }

    def _attention(self, society_id: UUID, today: date) -> list:
        db = self.db
        items = []

        def add(key: str, count: int, severity: str, **extra):
            if count:
                items.append({"key": key, "count": int(count), "severity": severity, **extra})

        # Money
        # Defaulters: the flats the Defaulters screen lists by default (dues outstanding over DEFAULT_MONTHS months
        # after the due date) and what they owe in all - its own "Defaulters" card, figure for figure.
        cutoff = months_before(today, DEFAULT_MONTHS)
        defaulters = [fd for fd in self._member_dues(society_id, today) if fd.overdue_beyond(cutoff) > 0]
        add("overdue_bills", len(defaulters), "high",
            amount=_money(sum((fd.total for fd in defaulters), ZERO)), months=DEFAULT_MONTHS)
        vendor_due = (db.query(VendorInvoice)
                      .filter(VendorInvoice.society_id == society_id, VendorInvoice.is_paid == False,
                              VendorInvoice.is_active == True,
                              VendorInvoice.due_date != None, VendorInvoice.due_date < today).all())
        add("vendor_bills_overdue", len(vendor_due), "high",
            amount=_money(sum((v.total_amount - (v.tds_amount or 0) - v.paid_amount for v in vendor_due), ZERO)))
        add("recurring_due", len(RecurringExpenseService(db).due(society_id)), "medium")

        # People
        in_30 = today + timedelta(days=30)
        agr = (db.query(AgreementTracker)
               .filter(AgreementTracker.society_id == society_id,
                       AgreementTracker.is_active == True,  # noqa: E712 (a removed tenant's agreement doesn't count)
                       AgreementTracker.status == AgreementStatus.ACTIVE,
                       AgreementTracker.end_date <= in_30).all())
        add("agreements_expired", sum(1 for a in agr if a.end_date < today), "high")
        add("agreements_expiring", sum(1 for a in agr if a.end_date >= today), "medium")
        # Profile edits and new family members both wait on the same office screen, so both count here.
        add("resident_changes", db.query(func.count(ResidentEditRequest.id)).filter(
            ResidentEditRequest.society_id == society_id,
            ResidentEditRequest.status == ResidentEditRequestStatus.PENDING).scalar()
            + db.query(func.count(ResidentFamilyRequest.id)).filter(
            ResidentFamilyRequest.society_id == society_id,
            ResidentFamilyRequest.status == FAMILY_PENDING).scalar(), "medium")
        add("password_resets", db.query(func.count(PasswordResetRequest.id)).filter(
            PasswordResetRequest.society_id == society_id,
            PasswordResetRequest.status == PasswordResetStatus.PENDING).scalar(), "medium")

        # Services
        now = datetime.utcnow()
        open_q = db.query(Complaint).filter(Complaint.society_id == society_id, Complaint.is_active == True,  # noqa: E712
                                            Complaint.status.in_(OPEN_STATUSES))
        add("complaints_old", open_q.filter(Complaint.created_at < now - timedelta(days=7)).count(), "high")
        add("complaints_open", open_q.count(), "info")
        add("amenity_requests", db.query(func.count(AmenityBooking.id)).filter(
            AmenityBooking.society_id == society_id,
            AmenityBooking.status == BookingStatus.PENDING).scalar(), "medium")

        # Staff
        # Punch-ins and punch-outs waiting for approval: both lists on the Approvals screen.
        punches = db.query(func.count(StaffAttendance.id)).filter(
            StaffAttendance.society_id == society_id, StaffAttendance.is_active == True,  # noqa: E712
            StaffAttendance.is_approved == False).scalar() or 0  # noqa: E712
        punches += db.query(func.count(StaffAttendance.id)).filter(
            StaffAttendance.society_id == society_id, StaffAttendance.is_active == True,  # noqa: E712
            StaffAttendance.check_out_time.isnot(None),
            StaffAttendance.is_checkout_approved == False).scalar() or 0  # noqa: E712
        add("punch_approvals", punches, "medium")
        add("leave_requests", db.query(func.count(StaffLeave.id)).filter(
            StaffLeave.society_id == society_id, StaffLeave.is_active == True,
            StaffLeave.status == LeaveStatus.PENDING).scalar(), "medium")

        # Stores
        add("low_stock", len(InventoryService(db).get_low_stock_items(society_id)), "medium")

        # Nothing is raised about a service the platform owner has switched off for this society.
        from app.core.services_catalog import off_services
        off = off_services(db, society_id)
        items = [i for i in items if ATTENTION_SERVICE.get(i["key"]) not in off]
        order = {"high": 0, "medium": 1, "info": 2}
        items.sort(key=lambda i: (order[i["severity"]], -i["count"]))
        return items

    # ── Public ───────────────────────────────────────────────────────────────

    def attention(self, society_id: UUID, today: date) -> list:
        """What needs the office's attention today, most urgent first (the same list the dashboard shows)."""
        return self._attention(society_id, today)

    def security(self, society_id: UUID) -> dict:
        """The gate's own summary (security roles): today's visitor figures only, nothing about money or people."""
        from app.core.services_catalog import off_services
        off = off_services(self.db, society_id)
        society = self.db.query(Society).filter(Society.id == society_id).first()
        tz = zone(getattr(society, "timezone", None))
        body = {
            "as_of": local_today(tz).isoformat(),
            "today": None if "visitors" in off else self._block("today", lambda: self._gate_today(society_id, tz)),
        }
        body["errors"] = list(self.errors)
        return body

    def society(self, society_id: UUID, cycle_id: Optional[UUID] = None) -> dict:
        """`cycle_id`: the billing cycle the collection card and its charts are about; by default the current one
        (see `current_cycle`). A cycle that is not this society's is a 404."""
        from app.core.services_catalog import off_services
        off = off_services(self.db, society_id)
        society = self.db.query(Society).filter(Society.id == society_id).first()
        tz = zone(getattr(society, "timezone", None))
        today = local_today(tz)
        cycles, selected, cycles_failed = [], None, False
        if cycle_id is not None:
            selected = self._find_cycle(society_id, cycle_id)          # a wrong id is the caller's error, not a block failing
        try:
            cycles = self._cycle_list(society_id)
            if selected is None:
                selected = self.current_cycle(cycles, today)
        except Exception:  # noqa: BLE001 - the cycle-based blocks cannot be worked out; the rest still load
            logger.exception("[dashboard] cycles failed")
            self.db.rollback()
            self.errors.extend(["cycles", "collection", "map"])
            cycles, selected, cycles_failed = [], None, True
        current = self.current_cycle(cycles, today)
        body = {
            "as_of": today.isoformat(),
            "cycles": [{"id": str(c.id), "name": c.name, "cycle_start": c.cycle_start.isoformat(),
                        "cycle_end": c.cycle_end.isoformat(), "is_current": current is not None and c.id == current.id}
                       for c in cycles],
            "selected_cycle_id": str(selected.id) if selected is not None else None,
            "collection": None if cycles_failed else self._block("collection", lambda: self._collection(society_id, today, selected)),
            "map": None if cycles_failed else self._block("map", lambda: self._flat_map(society_id, selected)),
            "money": None if "accounts" in off else self._block("money", lambda: self._money_block(society_id)),
            "occupancy": self._block("occupancy", lambda: self._occupancy(society_id)),
            "today": None if "visitors" in off else self._block("today", lambda: self._today(society_id, tz)),
            "staff": None if "staff" in off else self._block("staff", lambda: self._staff(society_id)),
            "attention": self._block("attention", lambda: self._attention(society_id, today), []),
        }
        body["errors"] = list(self.errors)      # [] when every block loaded
        return body
