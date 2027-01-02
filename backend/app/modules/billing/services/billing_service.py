"""
BillingService — maintenance billing workflow engine.

Workflow:
  Create FinancialPeriod → Create BillingCycle → Generate Bills per flat
  → Issue Bills → Record Payment → Update DueTracker → Generate Receipt
"""
import json
import logging
import re
import unicodedata
from datetime import datetime, date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID, uuid4
from fastapi import HTTPException, Request
from app.utils.local_time import society_today
from app.utils.date_sanity import check_payment_date
from sqlalchemy import func, or_
from sqlalchemy import inspect
from sqlalchemy.orm import Session, selectinload

from app.modules.billing.services.categories import apply_category
from app.modules.billing.models.billing import (
    FinancialPeriod, MaintenanceChargeConfig, BillingCycle,
    MaintenanceBill, InvoiceLineItem, PaymentReceipt, DueTracker, PenaltyRule, FlatCharge, FlatChargeStatus,
    OnlinePaymentSubmission, PaymentAllocation, ReconciliationStatus,
    BankStatementEntry, BankStatementMatchStatus,
    BillStatus, ChargeType, PaymentMode, ChargeBasis, MaintenanceSettings,
    MaintenanceElement, BillingExpenseAllocation, BillingExpenseSource,
)
from app.modules.billing.repositories.billing_repo import (
    FinancialPeriodRepo, ChargeConfigRepo, BillingCycleRepo,
    MaintenanceBillRepo, PaymentReceiptRepo, DueTrackerRepo, PenaltyRuleRepo,
    OnlinePaymentSubmissionRepo, BankStatementEntryRepo,
)
from app.models.flat import Flat
from app.models.society import Society
from app.models.wing import Wing
from app.models.resident import Resident
from app.modules.billing.services.advance_on_bill import advance_on_bill
from app.modules.billing.services.credit_notes import CreditNoteService
from app.modules.billing.services.bill_pdf import generate_bills_pdf, generate_maintenance_bill_pdf
from app.modules.billing.services.receipt_pdf import generate_payment_receipt_pdf
from app.modules.billing.services.maintenance_calculator import MaintenanceCalculator, default_settings
from app.modules.billing.services.period_expenses import (
    EXPENSE_MODES, MODE_PERIOD, PERIOD_BASES, is_period_head, overlapping_allocations,
)
from app.modules.billing.services.standard_elements import seed_standard_elements
from app.modules.billing.services.bill_locks import lock_bills, lock_receipt_series
from app.modules.billing.services.credit_ledger import (
    FUND, FUND_CHARGE_TYPES, check_ledger, ledger_kind, unissued_problems,
)
from app.models.user import User
from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService
from app.models.notification import NotificationType, NotificationChannel

ALLOWED_SCREENSHOT_MIME_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
MAX_SCREENSHOT_BYTES = 8 * 1024 * 1024  # 8 MB

RESIDENT_VISIBLE_BILL_STATUSES = (
    BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.PAID, BillStatus.OVERDUE,
)


def _flat_sort_key(number: str) -> tuple:
    """101 before 1001, 2A before 10: digits compare as numbers."""
    parts = re.findall(r"\d+|\D+", str(number or ""))
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p.lower()) for p in parts)


class BillingService:

    def __init__(self, db: Session):
        self.db           = db
        self.period_repo  = FinancialPeriodRepo(db)
        self.charge_repo  = ChargeConfigRepo(db)
        self.cycle_repo   = BillingCycleRepo(db)
        self.bill_repo    = MaintenanceBillRepo(db)
        self.receipt_repo = PaymentReceiptRepo(db)
        self.due_repo     = DueTrackerRepo(db)
        self.penalty_repo = PenaltyRuleRepo(db)
        self.online_payment_repo = OnlinePaymentSubmissionRepo(db)
        self.bank_statement_repo = BankStatementEntryRepo(db)

    @property
    def postings(self):
        """The society's books — every issued bill, cancellation and payment
        is posted to the accounts as it happens (see accounts/services/postings.py)."""
        if not hasattr(self, "_postings"):
            from app.modules.accounts.services.postings import AccountPostings
            self._postings = AccountPostings(self.db)
        return self._postings

    def _post(self, hook: str, *args) -> None:
        self.postings.run(hook, *args)

    @property
    def allocator(self):
        """Sets members' payments off against their open bills (see
        services/allocations.py)."""
        if not hasattr(self, "_allocator"):
            from app.modules.billing.services.allocations import PaymentAllocator
            self._allocator = PaymentAllocator(self.db, self)
        return self._allocator

    def _audit(self, action, entity, entity_type, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="billing",
                         entity_id=str(entity.id), entity_type=entity_type,
                         user=user, request=request, **kw)

    # ── Financial Periods ─────────────────────────────────────────────────────

    def create_period(self, data: dict, user: User) -> FinancialPeriod:
        assert_society_access(user, data.get("society_id"))
        period = FinancialPeriod(**data)
        return self.period_repo.create(period)

    def close_period(self, period_id: UUID, user: User) -> FinancialPeriod:
        p = self.period_repo.get(period_id)
        if not p: raise HTTPException(404, "Period not found")
        assert_society_access(user, p.society_id)
        if p.is_closed: raise HTTPException(409, "Period already closed")
        p.is_closed = True; p.closed_by = user.id
        self.db.commit(); self.db.refresh(p)
        return p

    def list_periods(self, society_id: UUID) -> List[FinancialPeriod]:
        return self.period_repo.get_by_society(society_id)

    # ── Charge Configuration ──────────────────────────────────────────────────

    @staticmethod
    def _sync_basis(data: dict) -> dict:
        """`is_per_sqft` predates `basis`; accept either and keep both
        columns consistent."""
        if data.get("basis") is not None:
            data["is_per_sqft"] = data["basis"] == ChargeBasis.PER_SQFT
        elif data.get("is_per_sqft") is not None:
            data["basis"] = ChargeBasis.PER_SQFT if data["is_per_sqft"] else ChargeBasis.FIXED
        return data

    def create_charge_config(self, data: dict, user: User) -> MaintenanceChargeConfig:
        assert_society_access(user, data.get("society_id"))
        data = {k: v for k, v in data.items() if v is not None}
        if data.get("element_id"):
            element = self.get_element(data["element_id"])
            if element.society_id != data["society_id"]:
                raise HTTPException(422, "That element belongs to a different society")
            chose_type = "charge_type" in data          # a caller's own type is not overridden by the element's
            for key, value in self._element_defaults(element).items():
                if value is not None and not (key == "category_id" and chose_type):
                    data.setdefault(key, value)
        if not data.get("charge_type") or not data.get("name"):
            raise HTTPException(422, "Pick an element, or give the charge head a type and name")
        apply_category(self.db, data["society_id"], data, field="charge_type")
        data = self._sync_basis(data)
        self._check_dates(data.get("effective_from"), data.get("effective_to"))
        self._check_auto_budget(data.get("auto_from_expenses"), data.get("element_id"), data.get("basis"),
                                data.get("expense_mode"))
        self._check_one_auto_head(data["society_id"], data.get("auto_from_expenses"), data.get("element_id"))
        self._check_two_wheeler(data.get("two_wheeler_rate"), data.get("basis"))
        self._check_parking_zone(data["society_id"], data.get("parking_zone_id"), data.get("basis"))
        self._check_head_ledger(data["society_id"], data.get("element_id"), data.get("charge_type"),
                                data.get("credit_ledger_id"))
        config = MaintenanceChargeConfig(**data)
        self.charge_repo.create(config)
        self._audit(AuditAction.CREATE, config, "ChargeConfig", user,
                    new_values={"name": data.get("name"), "amount": str(data.get("default_amount"))})
        self.db.refresh(config)
        return config

    def change_rate_from(self, config_id: UUID, from_date: date, amount: Decimal, user: User):
        """Change a typed amount from the start of a billing cycle: the head in force is ended the day before, and a new
        head with the same settings starts on `from_date` at `amount`. Returns (ended head, new head). Only a cycle
        start is allowed, so no cycle is billed partly under each rate."""
        old = self.get_charge_config(config_id)
        assert_society_access(user, old.society_id)
        if not old.is_active:
            raise HTTPException(422, "This charge head is switched off")
        if old.auto_from_expenses or old.basis == ChargeBasis.PARKING or old.parking_zone_id:
            raise HTTPException(422, "This head's amount is not typed here (it follows the books, the parking form, "
                                     "or a parking zone). Change it there.")
        if old.effective_from and from_date <= old.effective_from:
            raise HTTPException(422, f"This head starts on {old.effective_from:%d %b %Y}. Edit the head instead of "
                                     "changing its rate from an earlier date.")
        if old.effective_to and from_date > old.effective_to:
            raise HTTPException(422, f"This head already ends on {old.effective_to:%d %b %Y}.")
        starts_a_cycle = self.db.query(BillingCycle).filter(
            BillingCycle.society_id == old.society_id, BillingCycle.cycle_start == from_date,
            BillingCycle.is_active == True).first() is not None  # noqa: E712
        if not starts_a_cycle:
            raise HTTPException(422, f"{from_date:%d %b %Y} is not the start of a billing cycle. Create that cycle "
                                     "first, then change the rate from its start.")
        old_end = old.effective_to
        old.effective_to = from_date - timedelta(days=1)
        skip = {"id", "created_at", "updated_at", "default_amount", "effective_from", "effective_to", "is_active"}
        values = {a.key: getattr(old, a.key) for a in inspect(MaintenanceChargeConfig).column_attrs if a.key not in skip}
        new = MaintenanceChargeConfig(**values, default_amount=amount, effective_from=from_date,
                                      effective_to=old_end, is_active=True)
        self.db.add(new)
        self.db.flush()
        self._audit(AuditAction.UPDATE, old, "ChargeConfig", user,
                    old_values={"effective_to": str(old_end) if old_end else None},
                    new_values={"effective_to": str(old.effective_to)})
        self._audit(AuditAction.CREATE, new, "ChargeConfig", user,
                    new_values={"name": new.name, "amount": str(amount), "effective_from": str(from_date)})
        self.db.commit()
        self.db.refresh(old)
        self.db.refresh(new)
        return old, new

    @staticmethod
    def _check_dates(start, end):
        if start and end and end < start:
            raise HTTPException(422, "A charge head can't end before it starts")

    def _check_head_ledger(self, society_id, element_id, charge_type, ledger_id):
        """Only a head typed by hand carries its own ledger; one made from an element follows the element."""
        if not ledger_id:
            return
        if element_id:
            raise HTTPException(422, "Set the ledger on the maintenance element this charge head is made from")
        if ledger_kind(check_ledger(self.db, society_id, ledger_id)) != FUND and charge_type in FUND_CHARGE_TYPES:
            raise HTTPException(422, "A fund contribution must be credited to a ledger under Reserve Fund & Other Funds")

    def _check_parking_zone(self, society_id, zone_id, basis):
        """A zone-only head (Tower Parking AMC...) bills the holders of slots in one zone of this society, per slot held:
        it needs a fixed or equal-budget basis, which is what 'per slot' can mean."""
        if not zone_id:
            return
        from app.modules.parking.models.parking import ParkingZone
        zone = self.db.query(ParkingZone).filter(ParkingZone.id == zone_id, ParkingZone.society_id == society_id).first()
        if zone is None:
            raise HTTPException(422, "That parking zone does not belong to this society")
        if (basis or ChargeBasis.FIXED) not in (ChargeBasis.FIXED, ChargeBasis.BUDGET_EQUAL):
            raise HTTPException(422, "A parking-zone head must be fixed or an equal share of a budget "
                                     "(it is charged per slot held in the zone)")

    @staticmethod
    def _check_two_wheeler(rate, basis):
        """A separate two-wheeler rate belongs to a parking head, which charges per allotted slot."""
        if rate is not None and (basis or ChargeBasis.FIXED) != ChargeBasis.PARKING:
            raise HTTPException(422, "A two-wheeler rate is only for a parking charge head")

    @staticmethod
    def _check_auto_budget(auto, element_id, basis, mode=None):
        """"Budget from expenses" needs an element whose linked ledgers supply
        the spend, and a basis that can be worked out from spend. The mode is "trailing" (the last N months,
        annualised) or "period" (the cycle's own approved expenses, shared out exactly - fixed, per sq ft and the
        two budget bases only)."""
        if mode is not None and mode not in EXPENSE_MODES:
            raise HTTPException(422, "Expense mode must be 'trailing' or 'period'")
        if not auto:
            return
        from app.modules.billing.services.budget_suggestions import SUGGESTIBLE_BASES
        if not element_id:
            raise HTTPException(422, "Budget from expenses needs a charge head made from a maintenance element")
        if (basis or ChargeBasis.FIXED) not in SUGGESTIBLE_BASES:
            raise HTTPException(422, "Budget from expenses works for fixed, per sq ft and budget-based charge heads")
        if mode == MODE_PERIOD and (basis or ChargeBasis.FIXED) not in PERIOD_BASES:
            raise HTTPException(422, "Actual expenses of the period work for fixed, per sq ft and budget-based "
                                     "charge heads")

    def _check_one_auto_head(self, society_id, auto, element_id, exclude_id=None):
        """Two heads that both take an element's expenses would each bill the whole spend - the members would pay it
        twice. One 'budget from expenses' head per element."""
        if not auto or not element_id:
            return
        q = self.db.query(MaintenanceChargeConfig).filter(
            MaintenanceChargeConfig.society_id == society_id, MaintenanceChargeConfig.element_id == element_id,
            MaintenanceChargeConfig.auto_from_expenses == True,  # noqa: E712
            MaintenanceChargeConfig.is_active == True)  # noqa: E712
        if exclude_id:
            q = q.filter(MaintenanceChargeConfig.id != exclude_id)
        other = q.first()
        if other is not None:
            raise HTTPException(422, f"“{other.name}” already bills this element's expenses. Turn that one off first - "
                                     "two heads would charge the same spend twice.")

    def bill_actual_expenses(self, society_id: UUID, charge_ids: List[UUID], user: User,
                             element_ids: Optional[List[UUID]] = None):
        """Put the chosen heads on 'actual expenses of each billing cycle'. Returns (changed heads, skipped as
        [{id, name, reason}]). `element_ids` names elements that have spend but no head: an element with no active
        head gets one made from its standard calculation; one that has a head has that head switched. One head per
        element: a head is skipped when another head already bills that element's expenses (or was chosen earlier
        in this same request)."""
        assert_society_access(user, society_id)
        charge_ids = list(charge_ids)
        skipped = []
        for eid in (element_ids or []):
            el = self.get_element(eid)
            if el.society_id != society_id or not el.is_active:
                skipped.append({"id": str(eid), "name": "", "reason": "Not an active element of this society"})
                continue
            existing = self.db.query(MaintenanceChargeConfig).filter(
                MaintenanceChargeConfig.society_id == society_id, MaintenanceChargeConfig.element_id == el.id,
                MaintenanceChargeConfig.is_active == True).order_by(  # noqa: E712
                MaintenanceChargeConfig.auto_from_expenses.desc(), MaintenanceChargeConfig.created_at).first()
            if existing is not None:
                charge_ids.append(existing.id)
                continue
            if (el.default_basis or ChargeBasis.FIXED) not in PERIOD_BASES:
                skipped.append({"id": str(el.id), "name": el.name,
                                "reason": "Its standard calculation is not spend-based (percentage of construction "
                                          "cost or parking), so a head for it cannot follow expenses"})
                continue
            data = self._sync_basis({**self._element_defaults(el), "auto_from_expenses": True,
                                     "expense_mode": MODE_PERIOD})
            head = MaintenanceChargeConfig(**data, society_id=society_id, element_id=el.id)
            self.db.add(head)
            self.db.flush()
            self._audit(AuditAction.CREATE, head, "ChargeConfig", user,
                        new_values={"name": head.name, "expense_mode": MODE_PERIOD})
            charge_ids.append(head.id)
        heads = {c.id: c for c in self.db.query(MaintenanceChargeConfig).filter(
            MaintenanceChargeConfig.society_id == society_id, MaintenanceChargeConfig.id.in_(charge_ids))}
        taken = {}                                         # element id -> head already billing its expenses
        for c in self.db.query(MaintenanceChargeConfig).filter(
                MaintenanceChargeConfig.society_id == society_id, MaintenanceChargeConfig.is_active == True,  # noqa: E712
                MaintenanceChargeConfig.auto_from_expenses == True):  # noqa: E712
            taken[c.element_id] = c
        changed, seen = [], set()
        for cid in charge_ids:
            if cid in seen:
                continue
            seen.add(cid)
            c = heads.get(cid)
            if c is None:
                skipped.append({"id": str(cid), "name": "", "reason": "Not a charge head of this society"})
                continue
            reason = None
            if not c.is_active:
                reason = "This head is switched off"
            elif not c.element_id:
                reason = "Not made from a maintenance element, so there are no expenses to follow"
            elif (c.basis or ChargeBasis.FIXED) not in PERIOD_BASES:
                reason = "Its basis is not spend-based (percentage of construction cost or parking)"
            elif taken.get(c.element_id) is not None and taken[c.element_id].id != c.id:
                reason = f"“{taken[c.element_id].name}” already bills this element's expenses"
            if reason:
                skipped.append({"id": str(c.id), "name": c.name, "reason": reason})
                continue
            if not (c.auto_from_expenses and c.expense_mode == MODE_PERIOD):
                c.auto_from_expenses, c.expense_mode = True, MODE_PERIOD
                self._audit(AuditAction.UPDATE, c, "ChargeConfig", user,
                            new_values={"auto_from_expenses": "True", "expense_mode": MODE_PERIOD})
            taken[c.element_id] = c
            changed.append(c)
        self.db.commit()
        for c in changed:
            self.db.refresh(c)
        return changed, skipped

    def list_charge_configs(self, society_id: UUID) -> List[MaintenanceChargeConfig]:
        return self.charge_repo.get_by_society(society_id)

    def get_charge_config(self, config_id: UUID) -> MaintenanceChargeConfig:
        config = self.db.query(MaintenanceChargeConfig).filter(MaintenanceChargeConfig.id == config_id).first()
        if not config: raise HTTPException(404, "Charge head not found")
        return config

    def update_charge_config(self, config_id: UUID, data: dict, user: User) -> MaintenanceChargeConfig:
        # Only affects bills generated afterwards — existing bills keep their
        # own InvoiceLineItem copies of the rate/tax at generation time.
        config = self.get_charge_config(config_id)
        assert_society_access(user, config.society_id)
        old = {"name": config.name, "amount": str(config.default_amount), "active": config.is_active}
        data = self._sync_basis(dict(data))
        if data.get("charge_type") is None:
            data.pop("charge_type", None)                 # the column is required: null means "leave it"
        apply_category(self.db, config.society_id, data, current=config, field="charge_type")
        self._check_dates(data.get("effective_from", config.effective_from),
                          data.get("effective_to", config.effective_to))
        if "credit_ledger_id" in data or "charge_type" in data:
            self._check_head_ledger(config.society_id, config.element_id, data.get("charge_type", config.charge_type),
                                    data.get("credit_ledger_id", config.credit_ledger_id))
        auto_after = data.get("auto_from_expenses", config.auto_from_expenses)
        self._check_auto_budget(auto_after, config.element_id, data.get("basis", config.basis),
                                data.get("expense_mode", config.expense_mode))
        if "auto_from_expenses" in data or "expense_mode" in data:
            self._check_one_auto_head(config.society_id, auto_after, config.element_id, exclude_id=config.id)
        new_basis = data.get("basis", config.basis) or ChargeBasis.FIXED
        self._check_two_wheeler(data.get("two_wheeler_rate"), new_basis)
        self._check_parking_zone(config.society_id, data.get("parking_zone_id", config.parking_zone_id), new_basis)
        if new_basis != ChargeBasis.PARKING:
            data["two_wheeler_rate"] = None                # a head that leaves parking drops its two-wheeler rate
        for field, value in data.items():
            setattr(config, field, value)
        self._audit(AuditAction.UPDATE, config, "ChargeConfig", user, old_values=old,
                    new_values={k: str(v) for k, v in data.items()})
        self.db.commit(); self.db.refresh(config)
        return config

    # ── Maintenance element master ────────────────────────────────────────────

    @staticmethod
    def _element_defaults(element: MaintenanceElement) -> dict:
        return {
            "charge_type": element.category, "category_id": element.category_id, "name": element.name,
            "basis": element.default_basis, "default_amount": element.default_amount,
            "is_service_charge": element.is_service_charge,
            "gst_applicable": element.gst_applicable,
        }

    def list_elements(self, society_id: UUID, include_inactive: bool = False) -> List[MaintenanceElement]:
        """The first read for a society seeds the standard bye-law elements,
        so every society starts with a ready-made master."""
        q = self.db.query(MaintenanceElement).filter(MaintenanceElement.society_id == society_id)
        if q.count() == 0:
            seed_standard_elements(self.db, society_id)
            self.db.commit()
        if not include_inactive:
            q = q.filter(MaintenanceElement.is_active == True)
        return q.order_by(MaintenanceElement.sort_order, MaintenanceElement.name).all()

    def apply_standard_links(self, society_id: UUID, user: User) -> dict:
        """Give a society the standard elements and ledger links it is missing: adds any standard element or
        ledger that does not exist, and links every standard expense ledger that has NO link yet to the element it
        pays for. A link that is already set (even to a different element) is never changed. Returns the links made
        as [{ledger, element}] and how many standard ledgers were already linked."""
        assert_society_access(user, society_id)
        from app.modules.accounts.models.accounts import Account
        from app.modules.accounts.services.chart_of_accounts import (
            DEFAULT_ELEMENT_LINKS, link_default_elements, seed_society_defaults,
        )

        def linked_now() -> Dict[UUID, Optional[UUID]]:
            return {a.id: a.maintenance_element_id for a in self.db.query(Account).filter(
                Account.society_id == society_id, Account.system_key.in_(list(DEFAULT_ELEMENT_LINKS)))}

        before = linked_now()
        seed_society_defaults(self.db, society_id)
        link_default_elements(self.db, society_id)
        self.db.flush()
        names = dict(self.db.query(MaintenanceElement.id, MaintenanceElement.name).filter(
            MaintenanceElement.society_id == society_id))
        made = []
        for a in self.db.query(Account).filter(
                Account.society_id == society_id, Account.system_key.in_(list(DEFAULT_ELEMENT_LINKS))
        ).order_by(Account.code):
            if a.maintenance_element_id is not None and before.get(a.id) is None:
                made.append({"ledger": a.name, "element": names.get(a.maintenance_element_id, "")})
        already = sum(1 for v in before.values() if v is not None)
        self.db.commit()
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="billing", entity_id=str(society_id),
                         entity_type="Society", user=user,
                         new_values={"event": "standard_links_applied", "linked": len(made)})
        return {"linked": made, "already_linked": already}

    def _check_element_ledger(self, society_id, is_fund, ledger_id):
        """The ledger must be the society's own, and of the kind the element says it is."""
        if not ledger_id:
            return
        kind = ledger_kind(check_ledger(self.db, society_id, ledger_id))
        if is_fund is True and kind != FUND:
            raise HTTPException(422, "A fund contribution must be credited to a ledger under Reserve Fund & Other Funds")
        if is_fund is False and kind == FUND:
            raise HTTPException(422, "A fund ledger can only be used for a fund contribution")

    def get_element(self, element_id: UUID) -> MaintenanceElement:
        el = self.db.query(MaintenanceElement).filter(MaintenanceElement.id == element_id).first()
        if not el: raise HTTPException(404, "Maintenance element not found")
        return el

    def create_element(self, data: dict, user: User) -> MaintenanceElement:
        society_id = data["society_id"]
        assert_society_access(user, society_id)
        self.list_elements(society_id)  # make sure the standard set exists first
        existing = self.db.query(MaintenanceElement).filter(MaintenanceElement.society_id == society_id).all()
        base = re.sub(r"[^a-z0-9]+", "_", data["name"].lower()).strip("_")[:40] or "element"
        codes = {e.code for e in existing}
        code, n = base, 2
        while code in codes:
            code, n = f"{base}_{n}", n + 1
        data = {k: v for k, v in data.items() if v is not None}
        apply_category(self.db, society_id, data)
        self._check_element_ledger(society_id, data.get("is_fund_contribution"), data.get("credit_ledger_id"))
        data.setdefault("sort_order", max((e.sort_order for e in existing), default=0) + 10)
        el = MaintenanceElement(**data, code=code, is_system=False)
        self.db.add(el)
        self.db.flush()
        self._audit(AuditAction.CREATE, el, "MaintenanceElement", user, new_values={"name": el.name})
        self.db.commit(); self.db.refresh(el)
        return el

    def update_element(self, element_id: UUID, data: dict, user: User) -> MaintenanceElement:
        el = self.get_element(element_id)
        assert_society_access(user, el.society_id)
        if "is_fund_contribution" in data or "credit_ledger_id" in data:
            self._check_element_ledger(el.society_id, data.get("is_fund_contribution", el.is_fund_contribution),
                                       data.get("credit_ledger_id", el.credit_ledger_id))
        if data.get("category") is None:
            data.pop("category", None)                    # the column is required: null means "leave it"
        apply_category(self.db, el.society_id, data, current=el)
        for field, value in data.items():
            setattr(el, field, value)
        self._audit(AuditAction.UPDATE, el, "MaintenanceElement", user,
                    new_values={k: str(v) for k, v in data.items()})
        self.db.commit(); self.db.refresh(el)
        return el

    def create_charges_from_elements(self, society_id: UUID, items: List[dict],
                                      user: User) -> List[MaintenanceChargeConfig]:
        assert_society_access(user, society_id)
        """Bulk "load standard charge heads": one charge head per chosen
        element, using the element's defaults unless an amount is given.
        Elements that already have an active charge head are skipped."""
        in_use = {c.element_id for c in self.charge_repo.get_by_society(society_id) if c.element_id}
        to_create, missing = [], []
        for item in items:
            el = self.get_element(item["element_id"])
            if el.society_id != society_id or not el.is_active:
                raise HTTPException(422, f"'{el.name}' is not an active element of this society")
            if el.id in in_use:
                continue
            amount = item.get("amount") if item.get("amount") is not None else el.default_amount
            if amount is None:
                missing.append(el.name)
            else:
                to_create.append((el, amount))
                in_use.add(el.id)
        if missing:
            raise HTTPException(422, "Enter an amount for: " + ", ".join(missing))

        created = []
        for el, amount in to_create:
            data = self._sync_basis({**self._element_defaults(el), "default_amount": amount})
            config = MaintenanceChargeConfig(**data, society_id=society_id, element_id=el.id)
            self.db.add(config)
            created.append(config)
        self.db.flush()
        for c in created:
            self._audit(AuditAction.CREATE, c, "ChargeConfig", user,
                        new_values={"name": c.name, "amount": str(c.default_amount)})
        self.db.commit()
        for c in created:
            self.db.refresh(c)
        return created

    # ── Billing Cycle ─────────────────────────────────────────────────────────

    def create_cycle(self, data: dict, user: User, request=None) -> BillingCycle:
        assert_society_access(user, data.get("society_id"))
        cycle = BillingCycle(**data, created_by=user.id)
        self.cycle_repo.create(cycle)
        self._audit(AuditAction.CREATE, cycle, "BillingCycle", user, request,
                    new_values={"name": data.get("name"), "due_date": str(data.get("due_date"))})
        self.db.refresh(cycle)
        return cycle

    def set_cycle_due_date(self, cycle_id: UUID, due_date: date, user: User, request=None) -> BillingCycle:
        """Change a cycle's due date, and the due date printed on and charged against each of its bills that still
        stands (cancelled bills keep theirs). Interest on late payment counts from the bill's due date."""
        cycle = self.get_cycle(cycle_id)
        assert_society_access(user, cycle.society_id)
        old = cycle.due_date
        cycle.due_date = due_date
        for bill in cycle.bills:
            if bill.bill_status != BillStatus.CANCELLED:
                bill.due_date = due_date
        self._audit(AuditAction.UPDATE, cycle, "BillingCycle", user, request,
                    old_values={"due_date": str(old)}, new_values={"due_date": str(due_date)})
        self.db.commit()
        self.db.refresh(cycle)
        return cycle

    def update_cycle(self, cycle_id: UUID, changes: dict, user: User, request=None) -> tuple:
        """Correct a cycle's name, notes or period (a cycle made under the wrong month, say). Returns (cycle, bills
        whose period moved with it, bills that keep a period of their own).

        The period is what the bills and the next cycle are worked out from: the next cycle bills each flat from the
        day after its last bill's period ends, and a head billed on actual expenses refuses days another cycle has
        already billed. So when the dates change, the period of each bill that covers the whole cycle (and the
        expense working it was made from) moves with them. A bill with a period of its own (a flat billed from its
        possession date) keeps it. Bills not yet issued were worked out for the old dates, so the dates of a cycle
        that has any are left alone until those are regenerated or the cycle is deleted."""
        self._lock_cycle(cycle_id)
        cycle = self.cycle_repo.get(cycle_id)
        if not cycle: raise HTTPException(404, "Billing cycle not found")
        assert_society_access(user, cycle.society_id)
        old = {"name": cycle.name, "notes": cycle.notes,
               "cycle_start": cycle.cycle_start, "cycle_end": cycle.cycle_end}
        start = changes.get("cycle_start", cycle.cycle_start)
        end = changes.get("cycle_end", cycle.cycle_end)
        if end < start:
            raise HTTPException(422, "Cycle end date must be on or after the start date")
        dates_change = (start, end) != (cycle.cycle_start, cycle.cycle_end)
        bills = self.bill_repo.get_by_cycle(cycle_id)
        if dates_change and any(b.bill_status in (BillStatus.DRAFT, BillStatus.GENERATED) for b in bills):
            raise HTTPException(409, "Bills not yet issued were worked out for the current dates: regenerate them "
                                     "after the change, or issue them first. The name can be changed meanwhile.")
        moved = own = 0
        if dates_change:
            for b in bills:
                whole = (b.period_start in (None, old["cycle_start"])) and (b.period_end in (None, old["cycle_end"]))
                if whole:
                    b.period_start = start if b.period_start is not None else None
                    b.period_end = end if b.period_end is not None else None
                    moved += 1
                else:
                    own += 1
            for a in self.db.query(BillingExpenseAllocation).filter(BillingExpenseAllocation.cycle_id == cycle.id):
                if (a.period_start, a.period_end) == (old["cycle_start"], old["cycle_end"]):
                    a.period_start, a.period_end = start, end
            cycle.cycle_start, cycle.cycle_end = start, end
        if "name" in changes:
            cycle.name = changes["name"]
        if "notes" in changes:
            cycle.notes = changes["notes"]
        new = {"name": cycle.name, "notes": cycle.notes, "cycle_start": cycle.cycle_start, "cycle_end": cycle.cycle_end}
        self._audit(AuditAction.UPDATE, cycle, "BillingCycle", user, request,
                    old_values={k: str(v) for k, v in old.items() if v != new[k]},
                    new_values={**{k: str(v) for k, v in new.items() if v != old[k]}, "bills_period_moved": moved})
        self.db.commit()
        self.db.refresh(cycle)
        return cycle, moved, own

    def list_cycles(self, society_id: UUID) -> List[BillingCycle]:
        return self.cycle_repo.get_by_society(society_id)

    # ── Bill Generation ───────────────────────────────────────────────────────

    def _period_overlaps(self, calc: MaintenanceCalculator, cycle: BillingCycle) -> List[str]:
        """Period-expense heads whose dates overlap a period another cycle has already billed (its bills still
        stand): the same days' expenses would be charged twice. Checked on the dates alone, so it holds whether or
        not anything has been spent in the overlap yet."""
        out = []
        for charge in (c for c in calc.charges if is_period_head(c)):
            for prior in overlapping_allocations(self.db, cycle.society_id, charge.element_id,
                                                 cycle.cycle_start, cycle.cycle_end, cycle.id):
                prior_cycle = self.db.get(BillingCycle, prior.cycle_id)
                out.append(
                    f"{charge.name}: the expenses of {prior.period_start:%d %b %Y} – {prior.period_end:%d %b %Y} "
                    f"were already billed in “{prior_cycle.name if prior_cycle else 'another cycle'}”.")
        return out

    def _already_billed(self, cycle: BillingCycle, drafts) -> List[str]:
        """Charge heads and recurring charges that another cycle's live bill has already billed to the same flat for
        days this one covers. A bill made before lines recorded their head is matched by the line's wording and type."""
        if not drafts:
            return []
        start = min(d.period_start or cycle.cycle_start for d in drafts)
        end = max(d.period_end or cycle.cycle_end for d in drafts)
        rows = (self.db.query(MaintenanceBill, InvoiceLineItem)
                .join(InvoiceLineItem, InvoiceLineItem.bill_id == MaintenanceBill.id)
                .filter(MaintenanceBill.society_id == cycle.society_id,
                        MaintenanceBill.is_active == True,                                      # noqa: E712
                        MaintenanceBill.bill_status != BillStatus.CANCELLED,
                        or_(MaintenanceBill.cycle_id.is_(None), MaintenanceBill.cycle_id != cycle.id),
                        MaintenanceBill.period_start <= end, MaintenanceBill.period_end >= start)
                .all())
        billed: Dict[UUID, list] = {}
        for bill, line in rows:
            billed.setdefault(bill.flat_id, []).append((bill, line))
        found: Dict[tuple, set] = {}
        for draft in drafts:
            first, last = draft.period_start or cycle.cycle_start, draft.period_end or cycle.cycle_end
            for new in draft.lines:
                if not (new.charge_config_id or (new.flat_charge_id and new.recurring)):
                    continue
                for bill, old in billed.get(draft.flat.id, []):
                    if bill.period_start > last or bill.period_end < first:
                        continue
                    same_wording = old.description == new.description and old.charge_type == new.charge_type
                    if new.charge_config_id:
                        same = old.charge_config_id == new.charge_config_id or (old.flat_charge_id is None
                                                                               and same_wording)
                    else:
                        same = old.flat_charge_id == new.flat_charge_id or (
                            old.flat_charge_id is None and old.charge_config_id is None and same_wording)
                    if same:
                        key = (new.description, bill.period_start, bill.period_end)
                        found.setdefault(key, set()).add(draft.flat.id)
                        break
        return [f"'{name}' was already billed for {a:%d %b %Y} – {b:%d %b %Y} ({len(flats)} flat(s))."
                for (name, a, b), flats in sorted(found.items(), key=lambda item: (item[0][1], item[0][0]))]

    def generate_bills_for_cycle(self, cycle_id: UUID, user: User,
                                  request=None, charge_interest: bool = True,
                                  bill_date: Optional[date] = None) -> List[MaintenanceBill]:
        """
        Generate one MaintenanceBill per flat for a billing cycle.
        Uses active charge configs for the society.
        Prevents duplicate generation.
        """
        self._lock_cycle(cycle_id)
        bills = self._generate_bills(cycle_id, user, charge_interest=charge_interest, bill_date=bill_date)
        self.db.commit()
        self._audit_generated(self.cycle_repo.get(cycle_id), bills, user, request, charge_interest)
        return bills

    def _check_bill_date(self, cycle: BillingCycle, bill_date: date) -> None:
        """A chosen bill date is the date on the bill and on its entry in the accounts, so it cannot be in the future,
        and a bill cannot be dated after it falls due."""
        if bill_date > society_today(self.db, cycle.society_id):
            raise HTTPException(422, "The bill date can't be later than today")
        if bill_date > cycle.due_date:
            raise HTTPException(422, f"The bill date can't be after the due date ({cycle.due_date:%d %b %Y})")

    def _lock_cycle(self, cycle_id: UUID) -> None:
        """Take the society's and then the cycle's row for this transaction. Making or replacing every bill takes a
        while, and an app that timed out waiting often asks again: the second run waits here until the first has
        committed, then sees what it did, instead of both running at once and leaving two sets of bills. The society's
        row is what stops two cycles for the same dates, run together, from each billing the same charge. It is always
        taken first, so two runs cannot wait on each other."""
        society_id = self.db.query(BillingCycle.society_id).filter(BillingCycle.id == cycle_id).scalar()
        if society_id is not None:
            self.db.query(Society.id).filter(Society.id == society_id).with_for_update(key_share=True).first()
        self.db.query(BillingCycle).filter(BillingCycle.id == cycle_id).with_for_update() \
            .populate_existing().first()

    def _audit_generated(self, cycle: BillingCycle, bills: List[MaintenanceBill], user: User, request=None,
                         charge_interest: bool = True) -> None:
        self._audit(AuditAction.CREATE, cycle, "BillingCycle", user, request,
                    new_values={"bills_generated": len(bills), "total": str(cycle.total_amount_generated),
                                "interest_on_arrears": "charged" if charge_interest else "left out by choice"})

    def _generate_bills(self, cycle_id: UUID, user: User, keep_flats: Optional[set] = None,
                        charge_interest: bool = True, select: Optional[set] = None,
                        select_all: bool = False, bill_date: Optional[date] = None) -> List[MaintenanceBill]:
        """generate_bills_for_cycle without the commit and the audit entry (which commits), so a caller can undo it
        with a savepoint. `keep_flats` is for a regenerate: the flats whose bills of this cycle stand (issued or paid)
        are left out, and what those bills took of each actual-expense pool is not shared out again. None for a first
        generation."""
        cycle = self.cycle_repo.get(cycle_id)
        if not cycle: raise HTTPException(404, "Billing cycle not found")
        assert_society_access(user, cycle.society_id)
        # `select` (or `select_all`) bills only those flats, the others standing as they are: a flat that already has a
        # live bill in this cycle is refused when it is chosen, and skipped when all are asked for.
        selecting = select is not None or select_all
        partial = bool(keep_flats) or selecting
        if not partial:
            if cycle.is_finalized:
                raise HTTPException(409, "Billing cycle already finalized")

            # Check already generated
            existing = [b for b in self.bill_repo.get_by_cycle(cycle_id) if b.bill_status != BillStatus.CANCELLED]
            if existing:
                raise HTTPException(409, f"Bills already generated for this cycle ({len(existing)} bills)")

        calc = MaintenanceCalculator(self.db, cycle.society_id)
        calc.charge_interest = charge_interest
        if not calc.charges:
            raise HTTPException(422, "No charge configs found for this society. Add charges first.")
        if not calc.flats:
            raise HTTPException(422, "No active flats found for this society")
        if selecting:
            keep_flats = self._unselected_flats(cycle_id, calc, select, select_all)
            calc.whole_share = True
        if partial:
            calc.skip_flats = set(keep_flats)
            if not selecting:
                calc.pool_taken = self._pool_taken(cycle_id)

        if bill_date is not None:
            self._check_bill_date(cycle, bill_date)
        today = date.today()
        drafts = calc.calculate(cycle, today)
        overlaps = self._period_overlaps(calc, cycle)
        if overlaps:
            raise HTTPException(409, "These expenses are already billed - " + " ".join(overlaps))
        if calc.ledger_problems:
            raise HTTPException(422, "Bills not made - " + " ".join(calc.ledger_problems))
        duplicates = self._already_billed(cycle, drafts)
        if duplicates:
            raise HTTPException(409, "Already billed for this period - " + " ".join(duplicates))
        if not drafts:
            raise HTTPException(422, "Nothing to bill: " + " ".join(calc.warnings))

        # The working of each period-expense head is kept with the bills: what was in the pool, how it was shared and
        # the rate, so a line on a bill can always be traced back and re-added.
        allocation_rows = self._record_allocations(calc, cycle, drafts)

        # The bill, and its entry in the accounts, carry the billing cycle's start date (a bill for July to September
        # is dated 1 July however late it is generated), never a day later than today. Interest on arrears is still
        # counted up to `today`, the day the bills are generated. A date chosen by the person making the bills wins.
        bill_date = bill_date or min(cycle.cycle_start, today)
        # Everything the loop needs is read once, and the bills are written together at the end: a query or a flush
        # per flat made this take minutes for a large society.
        flat_ids = [d.flat.id for d in drafts]
        residents: Dict[UUID, UUID] = {}
        for flat_id, resident_id in (self.db.query(Resident.flat_id, Resident.id)
                                     .filter(Resident.flat_id.in_(flat_ids), Resident.is_active == True)  # noqa: E712
                                     .order_by(Resident.is_primary.desc())):
            residents.setdefault(flat_id, resident_id)
        numbers = self.bill_repo.next_invoice_numbers(cycle.society_id, len(drafts))
        bills = []
        for draft, number in zip(drafts, numbers):
            flat = draft.flat
            bill = MaintenanceBill(
                id=uuid4(),                          # known now, so the lines can point at it before it is written
                society_id=cycle.society_id, cycle_id=cycle_id,
                flat_id=flat.id, generated_by=user.id,
                resident_id=residents.get(flat.id),
                invoice_number=number,
                bill_status=BillStatus.GENERATED,
                bill_date=bill_date, due_date=cycle.due_date,
                period_start=draft.period_start or cycle.cycle_start, period_end=draft.period_end or cycle.cycle_end,
                subtotal=draft.subtotal, tax_amount=draft.tax,
                total_amount=draft.total, outstanding=draft.total, round_off=draft.round_off,
                previous_dues=draft.previous_dues,
                interest_working=json.dumps(draft.interest_working) if draft.interest_working else None,
            )
            self.db.add(bill)
            for l in draft.lines:
                if l.flat_charge_id:
                    # A one-off fine / additional charge is now on a bill; a recurring one stays active.
                    fc = self.db.get(FlatCharge, l.flat_charge_id)
                    if fc is not None and not fc.recurring:
                        fc.status = FlatChargeStatus.BILLED
                        fc.bill_id = bill.id
                alloc_row = allocation_rows.get(l.allocation_charge_id) if l.allocation_charge_id else None
                self.db.add(InvoiceLineItem(
                    bill_id=bill.id, charge_type=l.charge_type, description=l.description,
                    quantity=1.0, unit_rate=l.amount, amount=l.amount,
                    tax_percent=l.tax_percent, tax_amount=l.tax_amount, total=l.total,
                    allocation_id=alloc_row.id if alloc_row is not None else None,
                    credit_ledger_id=l.credit_ledger_id, charge_config_id=l.charge_config_id,
                    flat_charge_id=l.flat_charge_id,
                ))
            for earlier in draft.interest_bills:
                earlier.arrears_interest_upto = today

            bills.append(bill)

        # The bills first, then the trackers, locked as they are read: the same order a payment takes them in, and one
        # recorded while this runs cannot be overwritten.
        self.db.flush()
        trackers = self.due_repo.lock_or_create(flat_ids, cycle.society_id)
        for bill in bills:
            tracker = trackers[bill.flat_id]
            tracker.total_billed  += bill.total_amount
            tracker.outstanding   += bill.total_amount
            tracker.last_bill_date = bill_date

        cycle.is_finalized          = True
        if partial:
            # The bills that stand count too: the cycle's totals are those of every live bill.
            self.db.flush()
            live = [b for b in self.bill_repo.get_by_cycle(cycle_id) if b.bill_status != BillStatus.CANCELLED]
            cycle.total_flats_billed = len(live)
            cycle.total_amount_generated = sum(b.total_amount for b in live)
        else:
            cycle.total_flats_billed    = len(bills)
            cycle.total_amount_generated = sum(b.total_amount for b in bills)

        return bills

    def _pool_taken(self, cycle_id: UUID) -> Dict[UUID, Decimal]:
        """What the bills of this cycle that stand already took of each actual-expense head's pool (charge id ->
        amount), from the lines tied to the stored working."""
        rows = (self.db.query(BillingExpenseAllocation.charge_id, func.sum(InvoiceLineItem.amount))
                .join(InvoiceLineItem, InvoiceLineItem.allocation_id == BillingExpenseAllocation.id)
                .join(MaintenanceBill, MaintenanceBill.id == InvoiceLineItem.bill_id)
                .filter(MaintenanceBill.cycle_id == cycle_id, MaintenanceBill.is_active == True,   # noqa: E712
                        MaintenanceBill.bill_status != BillStatus.CANCELLED,
                        BillingExpenseAllocation.charge_id.isnot(None))
                .group_by(BillingExpenseAllocation.charge_id).all())
        return {charge_id: Decimal(total or 0) for charge_id, total in rows}

    # ── Regenerating a cycle's bills ──────────────────────────────────────────

    UNISSUED = (BillStatus.DRAFT, BillStatus.GENERATED)

    @classmethod
    def regenerate_blocker(cls, b: MaintenanceBill) -> Optional[str]:
        """Why this bill stays when its cycle's bills are regenerated, from the bill's own fields: None when it is
        replaced. A cancelled bill never stays as a live bill (its payments went back to the member's credit when it
        was cancelled); any other bill stays once it is issued, paid or part-paid."""
        if b.bill_status == BillStatus.CANCELLED:
            return None
        if (b.paid_amount or 0) > 0:
            return f"A payment has been recorded against bill {b.invoice_number}"
        if b.bill_status not in cls.UNISSUED or b.issued_at is not None:
            return f"Bill {b.invoice_number} has been issued"
        return None

    @classmethod
    def can_regenerate(cls, cycle: BillingCycle) -> bool:
        """Whether the cycle has bills to throw away and make again: some flat has no bill standing (issued or paid)
        and has an unissued or cancelled one. Cheap (no related rows), so the cycle list can show it; regenerating
        checks more."""
        bills = [b for b in cycle.bills if b.is_active]
        stay = {b.flat_id for b in bills if cls.regenerate_blocker(b) is not None}
        return bool(cycle.is_finalized and any(b.flat_id not in stay for b in bills))

    def _split_for_regenerate(self, bills: List[MaintenanceBill]) -> List[MaintenanceBill]:
        """The bills that stand while the cycle is regenerated: issued, paid or part-paid, or with a payment or
        receipt on them. Everything else (unissued, cancelled) is replaced. Raises when nothing can be replaced. A few
        queries for the whole cycle, not several per bill."""
        stay = self._standing_bills(bills)
        stay_flats = {b.flat_id for b in stay}
        if not any(b.flat_id not in stay_flats for b in bills):
            raise HTTPException(409, "Nothing to regenerate: every bill of this cycle has been issued or has a payment "
                                     "on it. Cancel a bill first to make it again.")
        return stay

    def _standing_bills(self, bills: List[MaintenanceBill]) -> List[MaintenanceBill]:
        """The bills that cannot simply be dropped: issued, paid or part-paid, or with a payment or receipt on them."""
        db = self.db
        live = [b for b in bills if b.bill_status != BillStatus.CANCELLED]
        ids = [b.id for b in live]
        with_payment = set()
        for chunk in self._chunks(ids):
            with_payment.update(i for (i,) in db.query(PaymentReceipt.bill_id).filter(
                PaymentReceipt.bill_id.in_(chunk), PaymentReceipt.is_reversed == False))       # noqa: E712
            with_payment.update(i for (i,) in db.query(PaymentAllocation.bill_id).filter(
                PaymentAllocation.bill_id.in_(chunk), PaymentAllocation.released_at.is_(None)))
            with_payment.update(i for (i,) in db.query(OnlinePaymentSubmission.bill_id).filter(
                OnlinePaymentSubmission.bill_id.in_(chunk)))
        return [b for b in live if self.regenerate_blocker(b) is not None or b.id in with_payment]

    def cycle_deletable(self, cycle: BillingCycle, bills: Optional[List[MaintenanceBill]] = None) -> Optional[str]:
        """Why a cycle cannot be deleted, or None when it can: only a cycle that has not been billed, that is with no
        bill issued (now or once, even if cancelled since) and none with a payment on it."""
        bills = self.bill_repo.get_by_cycle(cycle.id) if bills is None else bills
        if any(b.issued_at is not None for b in bills) or self._standing_bills(bills):
            return "Bills of this cycle have been issued, so it can't be deleted. Cancel a bill to correct it instead."
        return None

    def delete_cycle(self, cycle_id: UUID, user: User, request=None) -> dict:
        """Delete a cycle that has not been billed, with the bills made for it but never issued: what generating them
        did is undone first (the flats' running dues, the one-off charges they took up, the expense working)."""
        self._lock_cycle(cycle_id)
        cycle = self.cycle_repo.get(cycle_id)
        if not cycle: raise HTTPException(404, "Billing cycle not found")
        assert_society_access(user, cycle.society_id)
        bills = self.bill_repo.get_by_cycle(cycle_id)
        reason = self.cycle_deletable(cycle, bills)
        if reason:
            raise HTTPException(409, reason)
        name, removed = cycle.name, len(bills)
        self._remove_unissued_bills(cycle, bills)
        self.db.expire(cycle, ["bills"])
        self.db.delete(cycle)
        self._audit(AuditAction.DELETE, cycle, "BillingCycle", user, request,
                    old_values={"name": name, "bills_removed": removed})
        self.db.commit()
        return {"deleted": True, "cycle_id": str(cycle_id), "name": name, "bills_removed": removed}

    @staticmethod
    def _bill_label(b: MaintenanceBill) -> str:
        return f"{b.flat.wing.name + '-' if b.flat and b.flat.wing else ''}{b.flat.flat_number if b.flat else ''}"

    @staticmethod
    def _chunks(items, size: int = 400):
        items = list(items)
        for i in range(0, len(items), size):
            yield items[i:i + size]

    def _remove_unissued_bills(self, cycle: BillingCycle, bills: List[MaintenanceBill],
                               stay: Optional[List[MaintenanceBill]] = None) -> None:
        """Undo what generating the bills did, then delete them (a cancelled bill that had been issued is kept as a
        record): the flats' running dues, the one-off charges they took up, the interest that was counted on earlier
        bills, the expense working. `stay` are the bills of the cycle that stand (issued or paid) and are not in
        `bills`: their flats, running dues and expense working are left alone. Nothing is posted to the books by generating (that happens when a bill is issued),
        and an issued bill's posting was already cancelled with it. Flushed, not committed. Done in a handful of
        statements for the whole cycle, not a few per bill: a society has hundreds of bills and every statement is a
        round trip to the database."""
        db = self.db
        stay = stay or []
        stay_ids = {b.id for b in stay}
        stay_flats = {b.flat_id for b in stay}
        grace = 0
        settings = db.query(MaintenanceSettings).filter(MaintenanceSettings.society_id == cycle.society_id).first()
        if settings is not None:
            grace = settings.interest_grace_days or 0

        # A bill that was issued and then cancelled stays as the record of that invoice (its number, its posting and
        # the cancellation in the books); every other bill is deleted.
        kept = [b for b in bills if b.bill_status == BillStatus.CANCELLED and b.issued_at is not None]
        kept_ids = {b.id for b in kept}
        gone = [b for b in bills if b.id not in kept_ids]
        all_ids = [b.id for b in bills]
        gone_ids = [b.id for b in gone]
        flat_ids = {b.flat_id for b in bills}

        # The flats' running dues: a cancelled bill already took itself out of them.
        trackers = {}
        for chunk in self._chunks(flat_ids):
            for t in db.query(DueTracker).filter(DueTracker.flat_id.in_(chunk)):
                trackers[t.flat_id] = t
        for bill in bills:
            tracker = trackers.get(bill.flat_id)
            if tracker is not None and bill.bill_status != BillStatus.CANCELLED:
                tracker.total_billed -= bill.total_amount
                tracker.outstanding  -= bill.total_amount

        # One-off fines and charges that were on these bills go back to waiting for the next ones.
        for chunk in self._chunks(all_ids):
            db.query(FlatCharge).filter(FlatCharge.bill_id.in_(chunk), FlatCharge.status == FlatChargeStatus.BILLED) \
                .update({FlatCharge.status: FlatChargeStatus.ACTIVE, FlatCharge.bill_id: None},
                        synchronize_session="fetch")

        # Interest counted on earlier bills is counted again by the new bills, so give those days back.
        working = [(b, row) for b in bills for row in (json.loads(b.interest_working) if b.interest_working else [])]
        numbers = {row.get("bill") for _, row in working}
        earlier_by_number = {}
        for chunk in self._chunks(numbers):
            for e in db.query(MaintenanceBill).filter(MaintenanceBill.society_id == cycle.society_id,
                                                      MaintenanceBill.invoice_number.in_(chunk)):
                earlier_by_number[e.invoice_number] = e
        for bill, row in working:
            earlier = earlier_by_number.get(row.get("bill"))
            # the interest was counted up to the date saved in its working (the day the bill was generated)
            counted_to = date.fromisoformat(row["to"]) if row.get("to") else bill.bill_date
            if earlier is not None and earlier.arrears_interest_upto == counted_to:
                counted_from = date.fromisoformat(row["from"])
                earlier.arrears_interest_upto = (
                    None if counted_from <= earlier.due_date + timedelta(days=grace) else counted_from)
        db.flush()

        # Delete the bills and what hangs off them (the same as the database does on delete).
        for chunk in self._chunks(gone_ids):
            db.query(OnlinePaymentSubmission).filter(OnlinePaymentSubmission.bill_id.in_(chunk)) \
                .update({OnlinePaymentSubmission.bill_id: None}, synchronize_session="fetch")
            for model in (InvoiceLineItem, PaymentReceipt, PaymentAllocation):
                db.query(model).filter(model.bill_id.in_(chunk)).delete(synchronize_session="fetch")
            db.query(MaintenanceBill).filter(MaintenanceBill.id.in_(chunk)).delete(synchronize_session="fetch")
        # The expense working of the cycle goes, except what the bills that stand were made from; the lines of the
        # cancelled bills that are kept lose their link to the working that goes.
        standing = set()
        for chunk in self._chunks(stay_ids):
            standing.update(a for (a,) in db.query(InvoiceLineItem.allocation_id).filter(
                InvoiceLineItem.bill_id.in_(chunk), InvoiceLineItem.allocation_id.isnot(None)))
        allocation_ids = [a for (a,) in db.query(BillingExpenseAllocation.id).filter(
            BillingExpenseAllocation.cycle_id == cycle.id) if a not in standing]
        for chunk in self._chunks(kept_ids):
            db.query(InvoiceLineItem).filter(InvoiceLineItem.bill_id.in_(chunk),
                                             InvoiceLineItem.allocation_id.in_(allocation_ids)) \
                .update({InvoiceLineItem.allocation_id: None}, synchronize_session="fetch")
        for chunk in self._chunks(allocation_ids):
            db.query(BillingExpenseSource).filter(BillingExpenseSource.allocation_id.in_(chunk)) \
                .delete(synchronize_session="fetch")
            db.query(BillingExpenseAllocation).filter(BillingExpenseAllocation.id.in_(chunk)) \
                .delete(synchronize_session="fetch")
        db.flush()

        # The flats' last bill date, from the bills they still have.
        latest = {}
        for chunk in self._chunks(flat_ids):
            for flat_id, last in db.query(MaintenanceBill.flat_id, func.max(MaintenanceBill.bill_date)).filter(
                    MaintenanceBill.flat_id.in_(chunk), MaintenanceBill.cycle_id != cycle.id,
                    MaintenanceBill.bill_status != BillStatus.CANCELLED,
                    MaintenanceBill.is_active == True).group_by(MaintenanceBill.flat_id):          # noqa: E712
                latest[flat_id] = last
        for flat_id, tracker in trackers.items():
            if flat_id not in stay_flats:
                tracker.last_bill_date = latest.get(flat_id)
        if not stay:
            cycle.is_finalized = False
            cycle.total_flats_billed = 0
            cycle.total_amount_generated = 0

    def _unselected_flats(self, cycle_id: UUID, calc: MaintenanceCalculator, select: Optional[set],
                          select_all: bool) -> set:
        """The active flats of the society that this selection leaves out (they keep their bills, or get none). Raises
        when a chosen flat is not an active flat of the society or already has a live bill in this cycle."""
        all_ids = {f.id for f in calc.flats}
        billed = {b.flat_id for b in self.bill_repo.get_by_cycle(cycle_id) if b.bill_status != BillStatus.CANCELLED}
        if select_all:
            chosen = all_ids - billed
            if not chosen:
                raise HTTPException(409, "Every active flat already has a bill for this cycle")
        else:
            unknown = select - all_ids
            if unknown:
                raise HTTPException(422, "Some of the chosen flats are not active flats of this society")
            clash = select & billed
            if clash:
                labels = sorted(self._bill_label(b) for b in self.bill_repo.get_by_cycle(cycle_id)
                                if b.flat_id in clash and b.bill_status != BillStatus.CANCELLED)
                raise HTTPException(409, "These flats already have a bill for this cycle, so they are not made again: "
                                         + ", ".join(labels))
            chosen = select
        return all_ids - chosen

    def generate_selected_bills(self, cycle_id: UUID, flat_ids: Optional[List[UUID]], user: User, request=None,
                                charge_interest: bool = True,
                                bill_date: Optional[date] = None) -> List[MaintenanceBill]:
        """Make the bills of some flats of a cycle: the flats chosen (one or several), or every flat that has no bill yet
        when `flat_ids` is None. A flat that already has a bill in this cycle is never made again."""
        if flat_ids is not None and not flat_ids:
            raise HTTPException(422, "Choose at least one flat, or leave the list out to make bills for every flat")
        self._lock_cycle(cycle_id)
        cycle = self.cycle_repo.get(cycle_id)
        if not cycle: raise HTTPException(404, "Billing cycle not found")
        assert_society_access(user, cycle.society_id)
        select = set(flat_ids) if flat_ids is not None else None
        bills = self._generate_bills(cycle_id, user, charge_interest=charge_interest,
                                     select=select, select_all=select is None, bill_date=bill_date)
        self.db.commit()
        self._audit_generated(self.cycle_repo.get(cycle_id), bills, user, request, charge_interest)
        return bills

    def delete_unissued_bills(self, cycle_id: UUID, user: User, request=None) -> dict:
        """Delete every bill of a cycle that has not been issued or paid, and undo what making them did (the flats'
        running dues, the one-off charges, the interest counted on earlier bills, the expense working). The cycle
        itself stays, so its bills can be made again. Refused when any bill of the cycle has been issued or paid."""
        self._lock_cycle(cycle_id)
        cycle = self.cycle_repo.get(cycle_id)
        if not cycle: raise HTTPException(404, "Billing cycle not found")
        assert_society_access(user, cycle.society_id)
        bills = self.bill_repo.get_by_cycle(cycle_id)
        if not bills:
            raise HTTPException(409, "This cycle has no bills to delete")
        reason = self.cycle_deletable(cycle, bills)
        if reason:
            raise HTTPException(409, reason)
        removed = len([b for b in bills if b.bill_status != BillStatus.CANCELLED])
        self._remove_unissued_bills(cycle, bills)
        self._audit(AuditAction.DELETE, cycle, "BillingCycle", user, request,
                    old_values={"bills_removed": removed}, new_values={"deleted_bills": True})
        self.db.commit()
        return {"bills_removed": removed, "cycle_id": str(cycle_id)}

    def regenerate_bills_for_cycle(self, cycle_id: UUID, user: User, request=None, charge_interest: bool = True,
                                   bill_date: Optional[date] = None):
        """Replace a cycle's unissued bills with new ones made from today's charges, rules, expenses and flats. The
        old bills are deleted (cancelled ones too, unless they were issued: those stay as a record) and new ones
        created, and nothing else changes; if the new ones cannot be made (no charges, an expense already billed in
        another cycle …) the old bills stay exactly as they were. A bill that is issued or paid stays, and so does
        its flat's share: the new bills share only the actual expenses those bills did not already take.
        Returns (bills replaced, new bills, bills that stayed)."""
        self._lock_cycle(cycle_id)
        cycle = self.cycle_repo.get(cycle_id)
        if not cycle: raise HTTPException(404, "Billing cycle not found")
        assert_society_access(user, cycle.society_id)
        bills = self.bill_repo.get_by_cycle(cycle_id)
        if not cycle.is_finalized or not bills:
            raise HTTPException(409, "No bills have been generated for this cycle yet")
        stay = self._split_for_regenerate(bills)
        stay_ids = {b.id for b in stay}
        removable = [b for b in bills if b.id not in stay_ids]
        replaced = len([b for b in removable if b.bill_status != BillStatus.CANCELLED])
        savepoint = self.db.begin_nested()           # the old bills come back if the new ones cannot be made
        try:
            self._remove_unissued_bills(cycle, removable, stay)
            created = self._generate_bills(cycle_id, user, keep_flats={b.flat_id for b in stay},
                                           charge_interest=charge_interest, bill_date=bill_date)
            savepoint.commit()
        except Exception:
            savepoint.rollback()
            raise
        self.db.commit()
        self._audit(AuditAction.UPDATE, cycle, "BillingCycle", user, request,
                    new_values={"regenerated": True, "bills_replaced": replaced, "bills_kept": len(stay)})
        self._audit_generated(cycle, created, user, request, charge_interest)
        return replaced, created, len(stay)

    def _record_allocations(self, calc: MaintenanceCalculator, cycle: BillingCycle, drafts) -> dict:
        """Write the snapshot of every period-expense head (the pool, its vouchers, the method, the rate) and prove
        that the lines on the bills add up to the pool to the paisa; if they do not, nothing is written."""
        rows = {}
        for charge_id, alloc in calc.allocations.items():
            lines = [l.amount for d in drafts for l in d.lines if l.allocation_charge_id == charge_id]
            allocated = sum(lines, Decimal(0))
            if allocated != alloc.pool:
                raise HTTPException(500, f"{alloc.charge.name}: the shares (₹{allocated}) do not add up to the "
                                         f"expenses (₹{alloc.pool}); nothing was generated.")
            row = BillingExpenseAllocation(
                society_id=cycle.society_id, cycle_id=cycle.id, charge_id=charge_id,
                element_id=alloc.charge.element_id, charge_name=alloc.charge.name, element_name=alloc.element_name,
                method=alloc.method, period_start=alloc.period_start, period_end=alloc.period_end,
                pool_amount=alloc.pool, allocated_amount=allocated, eligible_flats=len(lines),
                total_weight=alloc.total_weight, rate=alloc.rate,
            )
            row.sources = [BillingExpenseSource(
                voucher_id=s.voucher_id, account_id=s.account_id, voucher_number=s.voucher_number,
                voucher_date=s.voucher_date, ledger_name=s.ledger_name, amount=s.amount) for s in alloc.sources]
            self.db.add(row)
            rows[charge_id] = row
        if rows:
            self.db.flush()
        return rows

    # ── Issuing ───────────────────────────────────────────────────────────────
    # A bill is issued once. The row is locked (FOR UPDATE) and its status read again under the lock, because a second
    # request, or a second "Issue All", can reach a bill after the first has issued it and a payment or advance has
    # settled it: writing "issued" over "paid" would lose the status the books and the member already rely on.
    # Nothing that runs while the lock is held may commit (notifications and audit entries are added with
    # `commit=False`); the one commit per bill comes after its voucher, settlement, notices and audit entry are in.

    def _lock_bill(self, bill_id: UUID) -> Optional[MaintenanceBill]:
        """The bill with its row locked and its columns read afresh, so the status is the committed one."""
        return (self.db.query(MaintenanceBill).filter(MaintenanceBill.id == bill_id)
                .with_for_update().populate_existing().one_or_none())

    @staticmethod
    def _issue_outcome(bill: MaintenanceBill) -> str:
        """What an issue attempt on this bill is, by its status: issued, already_issued, already_paid or skipped."""
        status = bill.bill_status
        if status == BillStatus.GENERATED:
            return "issued"
        if status in (BillStatus.ISSUED, BillStatus.OVERDUE):
            return "already_issued"
        if status in (BillStatus.PAID, BillStatus.PARTIALLY_PAID):
            return "already_paid"
        return "skipped"

    @classmethod
    def _not_issuable(cls, bill: MaintenanceBill) -> str:
        return {
            "already_issued": f"Bill {bill.invoice_number} is already issued",
            "already_paid": f"Bill {bill.invoice_number} is already {'paid' if bill.bill_status == BillStatus.PAID else 'part paid'}"
                            f" and has been issued",
        }.get(cls._issue_outcome(bill), f"Bill {bill.invoice_number} cannot be issued (status: {bill.bill_status.value})")

    def issue_blockers(self, bill: MaintenanceBill) -> List[str]:
        """Everything that stops this bill being issued, each as a sentence naming the bill; empty when it can be.
        Looks only (no changes): the lines must say where their money goes, that ledger must be open, and a bill with
        an amount must have lines."""
        problems = []
        unclassified = unissued_problems(self.db, bill)
        if unclassified:
            problems.append(f"Bill {bill.invoice_number} was made before fund and income ledgers had to be chosen "
                            f"({', '.join(sorted(set(unclassified)))}). Choose the ledgers, then regenerate the cycle's bills.")
        problems += [f"Bill {bill.invoice_number}: {p}" for p in self.postings.bill_ledger_problems(bill)]
        if not bill.line_items and (bill.total_amount or 0) > 0:
            problems.append(f"Bill {bill.invoice_number} has an amount but no charge lines. Regenerate the cycle's bills.")
        return problems

    def _issue(self, bill: MaintenanceBill, user: User, request=None, checked: bool = False) -> None:
        """Issue a bill the caller has locked and found GENERATED. Adds everything to the caller's transaction and
        commits nothing. `checked`: the caller has just run `issue_blockers` on this locked bill and found nothing."""
        if bill.bill_status != BillStatus.GENERATED:
            raise HTTPException(409, self._not_issuable(bill))
        problems = [] if checked else self.issue_blockers(bill)
        if problems:
            raise HTTPException(422, " ".join(problems))
        bill.bill_status = BillStatus.ISSUED
        bill.issued_at   = datetime.utcnow()
        self._post("post_bill", bill, user)
        self.db.flush()
        # Maintenance the flat's resident paid the developer before handover settles the new bill first (approved and
        # posted advances whose period covers it), then an advance the member paid the society is set off.
        self._adjust_developer_advance(bill, user)
        CreditNoteService(self.db).adjust_bill(bill, user)
        self.allocator.apply_credit(bill.flat_id, user)

        # Every active resident of the flat with an app login is notified,
        # not only bill.resident — the primary owner often has no account
        # while a co-owner or family member does.
        residents = self.db.query(Resident).filter(
            Resident.flat_id == bill.flat_id, Resident.is_active == True,
            Resident.user_id.isnot(None),
        ).all()
        for user_id in {r.user_id for r in residents}:
            NotificationService.send(
                db=self.db, user_id=user_id,
                title=f"Maintenance Bill Issued — {bill.invoice_number}",
                body=f"Bill of ₹{bill.total_amount} due by {bill.due_date}. Please pay on time.",
                type=NotificationType.INFO, channel=NotificationChannel.IN_APP,
                module="billing", entity_id=str(bill.id), commit=False,
            )

        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="billing", entity_id=str(bill.id),
                         entity_type="MaintenanceBill", user=user, request=request, commit=False,
                         new_values={"status": "issued", "amount": str(bill.total_amount)})

    def _adjust_developer_advance(self, bill: MaintenanceBill, user: Optional[User]) -> None:
        """Settle the bill from the flat's developer advances. Like the other postings it never fails the billing action:
        a failure is kept on the pending-postings list and "Run adjustments" repeats it safely."""
        from app.modules.developer_advance.services.adjustment import AdjustmentEngine
        try:
            with self.db.begin_nested():
                AdjustmentEngine(self.db).adjust_bill(bill, user)
        except Exception as exc:  # noqa: BLE001
            logging.getLogger(__name__).exception("[developer_advance] adjusting %s failed", bill.invoice_number)
            try:
                from app.modules.accounts.services.posting_errors import AccountingPostingErrorService
                AccountingPostingErrorService(self.db).record(bill.society_id, "developer_advance_adjustment", bill.id,
                                                              "adjust_developer_advance", exc)
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception("[developer_advance] could not record the failure")

    def issue_bill(self, bill_id: UUID, user: User, request=None) -> MaintenanceBill:
        bill = self.bill_repo.get(bill_id)
        if not bill: raise HTTPException(404, "Bill not found")
        assert_society_access(user, bill.society_id)
        with self.db.begin_nested():                  # a failure undoes this bill only, and its lock goes with it
            bill = self._lock_bill(bill_id)
            if bill.bill_status != BillStatus.GENERATED:
                raise HTTPException(409, self._not_issuable(bill))
            self._issue(bill, user, request)
        self.db.commit()
        self.db.refresh(bill)
        return bill

    def issue_all_bills(self, cycle_id: UUID, user: User, request=None, wing_id: Optional[UUID] = None) -> dict:
        """Issue the cycle's generated bills (of one wing when `wing_id` is given), each in its own transaction under
        its own lock.

        Nothing is changed unless every bill passes `issue_blockers` (422 names each one that does not). Requests can
        still overlap after that, so each bill is locked and its status read again before it is touched: one already
        issued, or since paid, is reported and left as it is. If something unexpected fails part-way, the bills
        already issued stay issued, the failure and the bills not tried are reported, and `complete` is False.

        Returns {issued, already_issued, already_paid, skipped, failed, not_attempted, complete, results}; `results`
        has one {bill_id, invoice_number, outcome, reason} per bill that was generated when the run began."""
        cycle = self.cycle_repo.get(cycle_id)
        if not cycle: raise HTTPException(404, "Billing cycle not found")
        assert_society_access(user, cycle.society_id)
        pending = sorted((b for b in self.bill_repo.get_by_cycle(cycle_id) if b.bill_status == BillStatus.GENERATED
                          and (wing_id is None or (b.flat is not None and b.flat.wing_id == wing_id))),
                         key=lambda b: str(b.id))
        if not pending:
            raise HTTPException(409, "No generated bills left to issue in this cycle")
        from app.modules.accounts.models.accounts import Account
        # Nothing is written during this first check, so what it needs is read once for all the bills: their lines and
        # the society's ledgers (held here so the session keeps them). Each bill is checked again under its own lock.
        held = [self.db.query(Account).filter(Account.society_id == cycle.society_id).all()]
        for chunk in self._chunks([b.id for b in pending]):
            held.append(self.db.query(MaintenanceBill).options(selectinload(MaintenanceBill.line_items))
                        .filter(MaintenanceBill.id.in_(chunk)).all())
        invalid = [(b.invoice_number, why) for b in pending for why in [" ".join(self.issue_blockers(b))] if why]
        if invalid:
            raise HTTPException(422, f"Nothing was issued: {len(invalid)} of {len(pending)} bills cannot be issued yet. "
                                     + " | ".join(f"{number}: {why}" for number, why in invalid))
        targets = [(b.id, b.invoice_number) for b in pending]
        del held            # every object still held is walked on each bill's commit

        results, failed_at = [], None
        for index, (bill_id, number) in enumerate(targets):
            row = {"bill_id": str(bill_id), "invoice_number": number, "outcome": None, "reason": None}
            results.append(row)
            try:
                with self.db.begin_nested():          # a failure undoes this bill only, and its lock goes with it
                    bill = self._lock_bill(bill_id)
                    if bill is None or bill.bill_status != BillStatus.GENERATED:
                        row["outcome"] = self._issue_outcome(bill) if bill is not None else "skipped"
                        row["reason"] = self._not_issuable(bill) if bill is not None else "The bill no longer exists"
                    else:
                        problems = self.issue_blockers(bill)
                        if problems:
                            row["outcome"], row["reason"] = "failed", " ".join(problems)
                        else:
                            self._issue(bill, user, request, checked=True)
                            row["outcome"] = "issued"
                self.db.commit()                      # one commit per bill, after everything of it is in
            except HTTPException as exc:
                row["outcome"], row["reason"] = "failed", str(exc.detail)
            except Exception as exc:  # noqa: BLE001 — reported per bill, never hidden
                logging.getLogger(__name__).exception("[billing] issuing %s failed", number)
                row["outcome"] = "failed"
                row["reason"] = str(exc) or type(exc).__name__
                failed_at = index
                break
        for bill_id, number in targets[len(results):]:
            results.append({"bill_id": str(bill_id), "invoice_number": number, "outcome": "not_attempted",
                            "reason": "Not tried: an earlier bill failed unexpectedly"})
        count = lambda name: sum(1 for r in results if r["outcome"] == name)      # noqa: E731
        summary = {name: count(name) for name in
                   ("issued", "already_issued", "already_paid", "skipped", "failed", "not_attempted")}
        summary["complete"] = summary["failed"] == 0 and summary["not_attempted"] == 0
        summary["results"] = results
        if failed_at is not None or summary["failed"]:
            summary["message"] = (f"Issue All did not finish: {summary['issued']} issued, {summary['failed']} failed, "
                                  f"{summary['not_attempted']} not tried. Bills already issued stay issued; fix the "
                                  f"cause and run Issue All again for the rest.")
        return summary

    def list_cycle_bills(self, cycle_id: UUID) -> List[MaintenanceBill]:
        if not self.cycle_repo.get(cycle_id):
            raise HTTPException(404, "Billing cycle not found")
        return self.bill_repo.get_by_cycle(cycle_id)

    def total_due_by_bill(self, bills: List[MaintenanceBill]) -> Dict[UUID, Decimal]:
        """What each bill's flat owes today: the bill's own balance plus what is still unpaid on the flat's issued bills
        of earlier periods (its arrears). Live, unlike `previous_dues`, so it falls as soon as money comes in. Earlier
        means an earlier billing period, not an earlier bill date: a past quarter billed late carries a later date than
        this month's bill. A bill not yet issued is never counted as an arrear of another; a cancelled one has nothing
        due."""
        from app.modules.billing.services.maintenance_calculator import INTEREST_BEARING
        open_bills: dict = {}
        for chunk in self._chunks(list({b.flat_id for b in bills})):
            for e, start in (self.db.query(MaintenanceBill, BillingCycle.cycle_start)
                             .join(BillingCycle, MaintenanceBill.cycle_id == BillingCycle.id)
                             .filter(MaintenanceBill.flat_id.in_(chunk), MaintenanceBill.is_active == True,  # noqa: E712
                                     MaintenanceBill.bill_status.in_(INTEREST_BEARING),
                                     MaintenanceBill.outstanding > 0)):
                open_bills.setdefault(e.flat_id, []).append((e, start))
        due = {}
        for b in bills:
            if b.bill_status == BillStatus.CANCELLED:
                due[b.id] = Decimal("0.00")
                continue
            mine = (b.cycle.cycle_start, b.created_at)
            due[b.id] = Decimal(b.outstanding or 0) + sum(
                (Decimal(e.outstanding) for e, start in open_bills.get(b.flat_id, [])
                 if e.cycle_id != b.cycle_id and (start, e.created_at) < mine), Decimal(0))
        return due

    def get_cycle(self, cycle_id: UUID) -> BillingCycle:
        cycle = self.cycle_repo.get(cycle_id)
        if not cycle: raise HTTPException(404, "Billing cycle not found")
        return cycle

    def preview_cycle(self, cycle_id: UUID) -> MaintenanceCalculator:
        """Dry run of generate_bills_for_cycle — nothing is written."""
        cycle = self.get_cycle(cycle_id)
        calc = MaintenanceCalculator(self.db, cycle.society_id)
        calc.drafts = calc.calculate(cycle, date.today())
        calc.cycle = cycle
        overlaps = self._period_overlaps(calc, cycle)
        calc.warnings.extend(overlaps)
        calc.blockers = overlaps + calc.ledger_problems
        if not cycle.is_finalized:
            calc.blockers += [f"Already billed: {m}" for m in self._already_billed(cycle, calc.drafts)]
        return calc

    # ── Maintenance rules ─────────────────────────────────────────────────────

    def get_maintenance_settings(self, society_id: UUID) -> MaintenanceSettings:
        return self.db.query(MaintenanceSettings).filter(
            MaintenanceSettings.society_id == society_id).first() or default_settings(society_id)

    def update_maintenance_settings(self, society_id: UUID, data: dict, user: User) -> MaintenanceSettings:
        assert_society_access(user, society_id)
        if "auto_approve_admin_expenses" in data:
            from app.core.dependencies import _user_has_permission
            if not _user_has_permission(user, "admin_committee"):
                raise HTTPException(403, "Only an admin or committee member can change who approves payments")
        settings = self.db.query(MaintenanceSettings).filter(
            MaintenanceSettings.society_id == society_id).first()
        if not settings:
            settings = default_settings(society_id)
            self.db.add(settings)
        for field, value in data.items():
            setattr(settings, field, value)
        self.db.flush()
        self._audit(AuditAction.UPDATE, settings, "MaintenanceSettings", user,
                    new_values={k: str(v) for k, v in data.items()})
        self.db.commit(); self.db.refresh(settings)
        return settings

    def cancel_bill(self, bill_id: UUID, reason: str, user: User) -> MaintenanceBill:
        bill = self.bill_repo.get(bill_id)
        if not bill: raise HTTPException(404, "Bill not found")
        assert_society_access(user, bill.society_id)
        bill = lock_bills(self.db, [bill.id])[bill.id]        # a payment cannot land between the checks and the cancel

        # What the developer advance settled goes back to the advance (reversal vouchers); a bill settled only that way
        # can then be cancelled like any unpaid bill.
        from app.modules.developer_advance.services.adjustment import AdjustmentEngine
        engine = AdjustmentEngine(self.db)
        by_advance = sum((a.amount for a in engine.live_for_bill(bill.id)), Decimal("0.00"))
        credit_notes = CreditNoteService(self.db)
        by_credit = credit_notes.on_bill(bill.id)
        if (bill.bill_status == BillStatus.PAID
                and bill.paid_amount - by_advance - by_credit >= bill.total_amount + bill.penalty_amount):
            raise HTTPException(409, "Cannot cancel a paid bill")
        engine.reverse_for_bill(bill, f"Bill {bill.invoice_number} cancelled: {reason}", user)
        credit_notes.reverse_for_bill(bill, f"Bill {bill.invoice_number} cancelled: {reason}", user)

        # Payments set off against it go back to the member's credit
        self.allocator.release_bill(bill, f"Bill {bill.invoice_number} cancelled: {reason}", user)

        # Reverse due tracker
        tracker = self.due_repo.get_by_flat(bill.flat_id)
        if tracker:
            tracker.total_billed -= bill.total_amount
            tracker.outstanding  -= bill.outstanding

        # One-off fines / charges that were on this bill go back to waiting for the next one
        for fc in self.db.query(FlatCharge).filter(FlatCharge.bill_id == bill.id,
                                                   FlatCharge.status == FlatChargeStatus.BILLED):
            fc.status = FlatChargeStatus.ACTIVE
            fc.bill_id = None

        bill.bill_status        = BillStatus.CANCELLED
        bill.cancelled_at       = datetime.utcnow()
        bill.cancellation_reason = reason
        self._post("cancel_bill", bill, user)
        self.db.flush()
        credit_notes.apply_to_open(bill.flat_id, user)        # what came back settles the flat's other bills
        self.allocator.apply_credit(bill.flat_id, user)
        self.db.commit()
        self.db.refresh(bill)
        return bill

    # ── Payment Recording ─────────────────────────────────────────────────────

    def _validate_bill_for_payment(self, bill: MaintenanceBill, amount: Decimal) -> None:
        """Shared by record_payment() and the on-bill path of
        create_online_payment_submission() — both apply a payment to a bill
        and must reject the same invalid states before touching anything."""
        if bill.bill_status == BillStatus.PAID:
            raise HTTPException(409, "Bill is already fully paid")
        if bill.bill_status == BillStatus.CANCELLED:
            raise HTTPException(409, "Cannot record payment for cancelled bill")
        if amount > bill.outstanding:
            raise HTTPException(422,
                f"Payment amount ₹{amount} exceeds outstanding ₹{bill.outstanding}")

    def _apply_payment_to_bill(self, bill: MaintenanceBill, amount: Decimal,
                                payment_date: date, user: User) -> None:
        """Mutates `bill` and its DueTracker in place — caller must have
        already validated via _validate_bill_for_payment() and is
        responsible for the commit."""
        bill.paid_amount += amount
        bill.outstanding  = bill.total_amount + bill.penalty_amount - bill.paid_amount

        if bill.outstanding <= 0:
            bill.bill_status = BillStatus.PAID
            bill.paid_at     = datetime.utcnow()
        else:
            bill.bill_status = BillStatus.PARTIALLY_PAID

        tracker = self.due_repo.get_or_create(bill.flat_id, bill.society_id)
        tracker.total_paid      += amount
        tracker.outstanding     -= amount
        tracker.last_payment_date = payment_date
        tracker.last_updated_by   = user.id

    def record_payment(self, data: dict, user: User, request=None) -> PaymentReceipt:
        bill = self.bill_repo.get(data["bill_id"])
        if not bill: raise HTTPException(404, "Bill not found")
        assert_society_access(user, bill.society_id)
        amount = Decimal(str(data["amount"]))
        check_payment_date(data["payment_date"], society_today(self.db, bill.society_id))
        lock_receipt_series(self.db, bill.society_id)         # the receipt book first, then the bill (see bill_locks)
        bill = lock_bills(self.db, [bill.id])[bill.id]        # lock, then check the committed status and outstanding
        self._validate_bill_for_payment(bill, amount)

        receipt_number = self.receipt_repo.next_receipt_number(bill.society_id)
        receipt = PaymentReceipt(
            **data,
            society_id=bill.society_id,
            flat_id=bill.flat_id,
            receipt_number=receipt_number,
            received_by=user.id,
        )
        self.db.add(receipt)
        self.db.flush()

        self._apply_payment_to_bill(bill, amount, data["payment_date"], user)
        self._post("post_receipt", receipt, user)

        self._audit(AuditAction.CREATE, receipt, "PaymentReceipt", user, request,
                    new_values={"amount": str(amount), "mode": data.get("payment_mode"),
                                "bill": bill.invoice_number})
        self.db.commit()
        self.db.refresh(receipt)
        return receipt

    # ── Queries ───────────────────────────────────────────────────────────────

    def get_bill(self, bill_id: UUID) -> MaintenanceBill:
        b = self.bill_repo.get(bill_id)
        if not b: raise HTTPException(404, "Bill not found")
        return b

    def get_flat_bills(self, flat_id: UUID, skip=0, limit=50) -> List[MaintenanceBill]:
        return self.bill_repo.get_by_flat(flat_id, skip, limit)

    def resident_flat_ids(self, user: User) -> set:
        return {r.flat_id for r in self.db.query(Resident).filter(
            Resident.user_id == user.id, Resident.is_active == True)}

    def get_my_bills(self, user: User) -> List[MaintenanceBill]:
        """Bills for every flat the user is an active resident of. Bills
        still at GENERATED haven't been released by the society yet, so
        they're hidden from residents along with cancelled ones."""
        flat_ids = self.resident_flat_ids(user)
        if not flat_ids:
            return []
        return self.db.query(MaintenanceBill).filter(
            MaintenanceBill.flat_id.in_(flat_ids),
            MaintenanceBill.is_active == True,
            MaintenanceBill.bill_status.in_(RESIDENT_VISIBLE_BILL_STATUSES),
        ).order_by(MaintenanceBill.bill_date.desc()).all()

    def generate_bill_pdf(self, bill_id: UUID, with_receipts: bool = True) -> bytes:
        bill = self.get_bill(bill_id)
        return generate_maintenance_bill_pdf(bill, self.get_maintenance_settings(bill.society_id),
                                             **self._bill_print_context(bill, with_receipts=with_receipts))

    def _cycle_print_items(self, cycle_id: UUID, wing_id: Optional[UUID], status: Optional[str],
                           with_receipts: bool) -> tuple:
        """The bills of a cycle to print, in wing and flat order, each with its print context: (cycle, items).
        Cancelled bills are left out unless asked for with `status`."""
        cycle = self.get_cycle(cycle_id)
        bills = self.list_cycle_bills(cycle_id)
        if status:
            try:
                wanted = BillStatus(status)
            except ValueError:
                raise HTTPException(400, "Unknown bill status")
            bills = [b for b in bills if b.bill_status == wanted]
        else:
            bills = [b for b in bills if b.bill_status != BillStatus.CANCELLED]
        if wing_id:
            bills = [b for b in bills if b.flat is not None and b.flat.wing_id == wing_id]
        if not bills:
            raise HTTPException(404, "There are no bills to print for this selection")
        bills.sort(key=lambda b: (b.flat.wing.name if b.flat and b.flat.wing else "",
                                  _flat_sort_key(b.flat.flat_number if b.flat else "")))
        settings = self.get_maintenance_settings(cycle.society_id)
        heads = self._element_heads(cycle.society_id)
        names = self._element_names(cycle.society_id)
        order = self._element_order(cycle.society_id)
        area_based = self._area_based_heads(cycle.society_id)
        # The lines of these bills and of every unpaid bill of the same flats, read together: reading them bill by
        # bill costs one query for each earlier bill of each flat, which grows with every month billed.
        held = self._with_lines(bills)                           # noqa: F841 — held so the session keeps them
        items = [{"bill": b, "settings": settings,
                  **self._bill_print_context(b, heads, with_receipts, names, order, area_based)}
                 for b in bills]
        return cycle, items

    def _with_lines(self, bills: List[MaintenanceBill]) -> list:
        """Load, in a few queries, the charge lines of `bills` and of their flats' bills that still have a balance."""
        found: list = []
        query = self.db.query(MaintenanceBill).options(selectinload(MaintenanceBill.line_items))
        people = (selectinload(MaintenanceBill.flat).selectinload(Flat.wing), selectinload(MaintenanceBill.resident),
                  selectinload(MaintenanceBill.flat).selectinload(Flat.residents))
        for chunk in self._chunks([b.id for b in bills]):
            found += self.db.query(MaintenanceBill).options(*people).filter(MaintenanceBill.id.in_(chunk)).all()
            found += query.filter(MaintenanceBill.id.in_(chunk)).all()
        for chunk in self._chunks(list({b.flat_id for b in bills})):
            found += query.filter(MaintenanceBill.flat_id.in_(chunk), MaintenanceBill.outstanding > 0).all()
        return found

    def generate_cycle_bills_pdf(self, cycle_id: UUID, wing_id: Optional[UUID] = None,
                                 status: Optional[str] = None, with_receipts: bool = True) -> tuple:
        """Every bill of a cycle in one PDF, a bill to a page (more where a bill runs on), flat by flat in wing
        order — what a society prints and hands round. Cancelled bills are left out unless asked for with `status`.
        Returns (pdf bytes, number of bills)."""
        cycle, items = self._cycle_print_items(cycle_id, wing_id, status, with_receipts)
        society = items[0]["bill"].society
        author = (society.name if society else None) or "Society"
        return generate_bills_pdf(items, title=f"Maintenance bills — {cycle.name}", author=author), len(items)

    @staticmethod
    def bill_file_name(bill: MaintenanceBill, cycle: BillingCycle) -> str:
        """Wing_Flat_Cycle.pdf for a bill, e.g. B-Wing_2305_Sept-2026-To-Nov-2026.pdf. Inside each part, anything but
        letters (with their vowel signs), digits and dashes becomes one dash."""
        def clean(text) -> str:
            kept = "".join(c if c == "-" or unicodedata.category(c)[0] in "LMN" else "-" for c in str(text or ""))
            return re.sub("-+", "-", kept).strip("-") or "x"
        wing = bill.flat.wing.name if bill.flat and bill.flat.wing else "Wing"
        flat = bill.flat.flat_number if bill.flat else "Flat"
        return f"{clean(wing)}_{clean(flat)}_{clean(cycle.name if cycle else bill.invoice_number)}.pdf"

    def generate_cycle_bills_zip(self, cycle_id: UUID, wing_id: Optional[UUID] = None,
                                 status: Optional[str] = None, with_receipts: bool = True) -> tuple:
        """Every bill of a cycle as its own PDF inside one ZIP, each named Wing_Flat_Cycle.pdf. Same selection
        as the one-PDF print. Returns (zip bytes, number of bills)."""
        import zipfile
        from io import BytesIO
        cycle, items = self._cycle_print_items(cycle_id, wing_id, status, with_receipts)
        society = items[0]["bill"].society
        author = (society.name if society else None) or "Society"
        buf = BytesIO()
        used: dict = {}
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for item in items:
                name = self.bill_file_name(item["bill"], cycle)
                n = used.get(name, 0)
                used[name] = n + 1
                if n:                                           # a flat with two bills in the selection: keep both
                    name = f"{name[:-4]}_{n + 1}.pdf"
                pdf = generate_bills_pdf([item], title=f"Maintenance bill — {item['bill'].invoice_number}",
                                         author=author)
                zf.writestr(name, pdf)
        return buf.getvalue(), len(items)

    def _element_heads(self, society_id: UUID) -> dict:
        """{charge head name: standard element code} for a society."""
        rows = (
            self.db.query(MaintenanceChargeConfig.name, MaintenanceElement.code)
            .join(MaintenanceElement, MaintenanceElement.id == MaintenanceChargeConfig.element_id)
            .filter(MaintenanceChargeConfig.society_id == society_id)
            .all()
        )
        return {name: code for name, code in rows}

    def _element_names(self, society_id: UUID) -> dict:
        """{charge head name: the name of the maintenance element it was created from} for a society: what the classic
        bill prints each head under, so the bill reads element by element."""
        rows = (
            self.db.query(MaintenanceChargeConfig.name, MaintenanceElement.name)
            .join(MaintenanceElement, MaintenanceElement.id == MaintenanceChargeConfig.element_id)
            .filter(MaintenanceChargeConfig.society_id == society_id)
            .all()
        )
        return {head: element for head, element in rows}

    def _element_order(self, society_id: UUID) -> dict:
        """{charge head name: the sort order of the maintenance element it was created from}: the order the society
        arranged its elements in on the Maintenance Elements screen, which the Boxed bill lists them in."""
        rows = (
            self.db.query(MaintenanceChargeConfig.name, MaintenanceElement.sort_order)
            .join(MaintenanceElement, MaintenanceElement.id == MaintenanceChargeConfig.element_id)
            .filter(MaintenanceChargeConfig.society_id == society_id)
            .all()
        )
        return {head: order for head, order in rows}

    def _area_based_heads(self, society_id: UUID) -> set:
        """The names of the society's charge heads that are worked out on a flat's area (per sq ft, a % of its
        construction cost, a budget split by area): the ADDA bill says so in its Rate/Comments."""
        rows = (
            self.db.query(MaintenanceChargeConfig.name)
            .filter(MaintenanceChargeConfig.society_id == society_id,
                    MaintenanceChargeConfig.basis.in_([ChargeBasis.PER_SQFT, ChargeBasis.CONSTRUCTION_COST_PCT,
                                                       ChargeBasis.BUDGET_AREA]))
            .all()
        )
        return {name for (name,) in rows}

    def _last_payment(self, bill: MaintenanceBill):
        """The most recent payment the flat had made by the day the bill was generated, whatever it was for (against a
        bill, on account, or an advance): receipts not reversed and recorded payments not rejected. None if there is
        none. Printed on the bill as its last receipt."""
        cutoff = bill.created_at.date() if bill.created_at else date.today()
        found = []
        receipt = (self.db.query(PaymentReceipt)
                   .filter(PaymentReceipt.flat_id == bill.flat_id, PaymentReceipt.is_reversed == False,
                           PaymentReceipt.payment_date <= cutoff)
                   .order_by(PaymentReceipt.payment_date.desc(), PaymentReceipt.created_at.desc()).first())
        recorded = (self.db.query(OnlinePaymentSubmission)
                    .filter(OnlinePaymentSubmission.flat_id == bill.flat_id, OnlinePaymentSubmission.is_active == True,
                            OnlinePaymentSubmission.status != ReconciliationStatus.REJECTED,
                            OnlinePaymentSubmission.payment_date <= cutoff)
                    .order_by(OnlinePaymentSubmission.payment_date.desc(),
                              OnlinePaymentSubmission.created_at.desc()).first())
        for p in (receipt, recorded):
            if p is not None:
                found.append(p)
        return max(found, key=lambda p: (p.payment_date, p.created_at or datetime.min)) if found else None

    def _bill_print_context(self, bill: MaintenanceBill, heads: Optional[dict] = None,
                            with_receipts: bool = True, names: Optional[dict] = None,
                            order: Optional[dict] = None, area_based: Optional[set] = None) -> dict:
        """What the printed bill needs beyond the bill itself: which standard
        element each charge head came from (decides the bill head it's shown
        under) and where its element stands in the society's list, the unpaid interest inside the arrears, and
        the flat's last payment (its receipt prints at the foot, unless `with_receipts` is off)."""
        if heads is None:
            heads = self._element_heads(bill.society_id)
        if names is None:
            names = self._element_names(bill.society_id)
        if order is None:
            order = self._element_order(bill.society_id)
        if area_based is None:
            area_based = self._area_based_heads(bill.society_id)
        earlier = (
            self.db.query(MaintenanceBill)
            .filter(MaintenanceBill.flat_id == bill.flat_id, MaintenanceBill.id != bill.id,
                    MaintenanceBill.cycle_id != bill.cycle_id, MaintenanceBill.is_active == True,
                    MaintenanceBill.bill_status != BillStatus.CANCELLED,
                    MaintenanceBill.bill_date <= bill.bill_date,
                    MaintenanceBill.created_at < bill.created_at)
            .order_by(MaintenanceBill.bill_date.desc(), MaintenanceBill.created_at.desc())
            .all()
        )
        # Interest is billed as a PENALTY line; what's still unpaid of it is
        # at most the bill's outstanding (payments settle the bill as a whole).
        interest = sum((
            min(Decimal(b.outstanding), sum((Decimal(li.total) for li in b.line_items
                                             if li.charge_type == ChargeType.PENALTY), Decimal(0)))
            for b in earlier if b.outstanding and b.outstanding > 0), Decimal(0))
        return {
            "element_codes": heads,
            "element_names": names,
            "element_order": order,
            "area_based": area_based,
            "accumulated_interest": interest,
            "last_payment": self._last_payment(bill) if with_receipts else None,
            "advance": advance_on_bill(self.db, bill),
        }

    def get_overdue_bills(self, society_id: UUID) -> List[MaintenanceBill]:
        return self.bill_repo.get_overdue(society_id)

    def get_outstanding_bills(self, society_id: UUID) -> List[MaintenanceBill]:
        return self.bill_repo.get_outstanding_by_society(society_id)

    def get_flat_receipts(self, flat_id: UUID, skip=0, limit=50) -> List[PaymentReceipt]:
        return self.receipt_repo.get_by_flat(flat_id, skip, limit)

    def get_flat_due(self, flat_id: UUID, society_id: UUID) -> DueTracker:
        return self.due_repo.get_or_create(flat_id, society_id)

    def get_all_outstanding_dues(self, society_id: UUID) -> List[DueTracker]:
        return self.due_repo.get_all_outstanding(society_id)

    # ── Penalty Rules ─────────────────────────────────────────────────────────

    def create_penalty_rule(self, data: dict, user: User) -> PenaltyRule:
        # The rule belongs to the caller's own society; a society named in the request is checked, never trusted.
        data["society_id"] = resolve_create_society_id(user, data.get("society_id"))
        rule = PenaltyRule(**data)
        return self.penalty_repo.create(rule)

    def list_penalty_rules(self, society_id: UUID) -> List[PenaltyRule]:
        return self.penalty_repo.get_active(society_id)

    # ── Payment receipts (on-bill or on-account, single entry point) ─────────
    #
    # A resident saying "I have paid" (payment_claims) must attach proof for
    # these modes; the office recording a payment never has to.
    SCREENSHOT_REQUIRED_MODES = {
        PaymentMode.UPI, PaymentMode.BANK_TRANSFER, PaymentMode.NEFT,
        PaymentMode.RTGS, PaymentMode.ONLINE_GATEWAY,
    }

    def create_online_payment_submission(
        self, *, flat_id: UUID, amount: Decimal, payment_date: date,
        payment_mode, transaction_ref: Optional[str], bank_name: Optional[str],
        notes: Optional[str], user: User,
        bill_id: Optional[UUID] = None,
        screenshot_bytes: Optional[bytes] = None, screenshot_mime_type: Optional[str] = None,
        screenshot_file_name: Optional[str] = None,
        purpose: ChargeType = ChargeType.MAINTENANCE,
        deposit_account_id: Optional[UUID] = None,
    ) -> OnlinePaymentSubmission:
        flat = self.db.query(Flat).filter(Flat.id == flat_id, Flat.is_active == True).first()
        if not flat:
            raise HTTPException(404, "Flat not found")
        wing = self.db.query(Wing).filter(Wing.id == flat.wing_id).first()
        if not wing:
            raise HTTPException(404, "Wing not found for this flat")
        assert_society_access(user, wing.society_id)
        lock_receipt_series(self.db, wing.society_id)         # the receipt book first, then the bill (see bill_locks)

        if amount <= 0:
            raise HTTPException(422, "Amount must be greater than zero")
        check_payment_date(payment_date, society_today(self.db, wing.society_id))

        if deposit_account_id is not None:
            from app.modules.accounts.models.accounts import Account
            ledger = self.db.query(Account).filter(Account.id == deposit_account_id).first()
            if not ledger or ledger.society_id != wing.society_id or not ledger.is_active or not (
                    ledger.is_cash or ledger.is_bank):
                raise HTTPException(422, "Choose a cash or bank ledger of this society for the money to go into")
            if (payment_mode == PaymentMode.CASH) != bool(ledger.is_cash):
                raise HTTPException(422, "Cash goes into a cash ledger, and any other payment into a bank ledger")

        if screenshot_bytes:
            if len(screenshot_bytes) > MAX_SCREENSHOT_BYTES:
                raise HTTPException(422, f"Screenshot exceeds the {MAX_SCREENSHOT_BYTES // (1024*1024)}MB limit")
            if screenshot_mime_type not in ALLOWED_SCREENSHOT_MIME_TYPES:
                raise HTTPException(422, f"Unsupported image type: {screenshot_mime_type}")

        # On-bill: apply immediately, same accounting path as record_payment().
        # Reconciliation (below) is a separate, later check — it doesn't gate
        # the bill being marked paid or the receipt being issued.
        bill = None
        if bill_id is not None:
            bill = self.bill_repo.get(bill_id)
            if not bill:
                raise HTTPException(404, "Bill not found")
            if bill.flat_id != flat.id:
                raise HTTPException(422, "Bill does not belong to this flat")
            bill = lock_bills(self.db, [bill.id])[bill.id]    # lock, then check the committed status and outstanding
            self._validate_bill_for_payment(bill, amount)

        # Cash has no bank statement to reconcile against — treat it as
        # settled immediately. Every other mode, cheque included (can still
        # bounce), starts PENDING for a manager to clear later.
        status = (ReconciliationStatus.RECONCILED if payment_mode == PaymentMode.CASH
                  else ReconciliationStatus.PENDING)

        receipt_number = self.online_payment_repo.next_receipt_number(wing.society_id)
        submission = OnlinePaymentSubmission(
            society_id=wing.society_id, wing_id=wing.id, flat_id=flat.id,
            bill_id=bill.id if bill else None,
            recorded_by=user.id, receipt_number=receipt_number,
            amount=amount, payment_date=payment_date, payment_mode=payment_mode,
            transaction_ref=transaction_ref, bank_name=bank_name, notes=notes,
            purpose=purpose, deposit_account_id=deposit_account_id,
            status=status,
            screenshot_data=screenshot_bytes, screenshot_mime_type=screenshot_mime_type,
            screenshot_file_name=screenshot_file_name,
        )
        self.db.add(submission)
        self.db.flush()

        # Against the chosen bill, or set off against the flat's open bills
        # oldest first; anything left is the member's advance.
        if bill is not None:
            self.allocator.allocate(submission, bill, amount, user)
            self.allocator._sync_advance(flat.id, user)
        else:
            self.allocator.apply_credit(flat.id, user)
        self._post("post_online_payment", submission, user)

        self._audit(AuditAction.CREATE, submission, "OnlinePaymentSubmission", user,
                    new_values={"amount": str(amount), "flat": flat.flat_number,
                                "receipt_number": receipt_number,
                                "bills": [a.bill.invoice_number for a in submission.allocations]})
        self.db.commit()
        self.db.refresh(submission)
        return submission

    def get_online_payment_submission(self, submission_id: UUID, user: Optional[User] = None) -> OnlinePaymentSubmission:
        s = self.online_payment_repo.get(submission_id)
        if not s: raise HTTPException(404, "Payment submission not found")
        if user is not None:
            assert_society_access(user, s.society_id)
        return s

    def list_online_payment_submissions(self, society_id: UUID, status=None,
                                         wing_id=None, flat_id=None,
                                         skip=0, limit=50) -> List[OnlinePaymentSubmission]:
        return self.online_payment_repo.get_by_society(
            society_id, status=status, wing_id=wing_id, flat_id=flat_id, skip=skip, limit=limit)

    def _require_open_deposit_ledger(self, sub: OnlinePaymentSubmission) -> None:
        """A payment whose entry is cancelled and posted again (a date correction, or reinstating a rejected payment) must
        have somewhere to post. If the cash or bank ledger it was paid into has been closed, refuse before anything is
        cancelled: the entry that is in the books stays, and so do the payment, its allocations and its date."""
        ledger = sub.deposit_account if sub.deposit_account_id else None
        if ledger is not None and not ledger.is_active:
            raise HTTPException(409, f"Payment {sub.receipt_number} was paid into '{ledger.name}', which is closed, so its "
                                     f"entry in the books cannot be posted again. Reopen '{ledger.name}' in the Chart of "
                                     f"Accounts, then try again. Nothing was changed.")

    def _require_posted(self, sub: OnlinePaymentSubmission) -> None:
        """After a payment's entry is posted again it must be in the books; if it is not (the posting is allowed to fail
        quietly elsewhere), the whole operation is undone by the caller's savepoint instead of being reported as done."""
        from app.modules.accounts.services.postings import AccountPostings
        if not AccountPostings(self.db).active_voucher("online_payment", sub.id):
            raise HTTPException(409, f"Payment {sub.receipt_number} could not be posted to the books again, so nothing was "
                                     f"changed. Check the Accounts screen for the reason, then try again.")

    def update_online_payment_status(self, submission_id: UUID, status: ReconciliationStatus,
                                      review_notes: Optional[str], user: User) -> OnlinePaymentSubmission:
        submission = self.get_online_payment_submission(submission_id, user)
        reinstating = submission.status == ReconciliationStatus.REJECTED and status != ReconciliationStatus.REJECTED
        if reinstating:
            self._require_open_deposit_ledger(submission)
            with self.db.begin_nested():                       # all of it, or none of it
                self._apply_payment_status(submission, status, review_notes, user)
                self._require_posted(submission)
        else:
            self._apply_payment_status(submission, status, review_notes, user)
        self._audit(AuditAction.UPDATE, submission, "OnlinePaymentSubmission", user,
                    new_values={"status": status.value, "receipt_number": submission.receipt_number})
        self.db.commit()
        self.db.refresh(submission)
        return submission

    def _apply_payment_status(self, submission: OnlinePaymentSubmission, status: ReconciliationStatus,
                              review_notes: Optional[str], user: User) -> None:
        was_rejected = submission.status == ReconciliationStatus.REJECTED
        submission.status = status
        if status == ReconciliationStatus.REJECTED and not was_rejected:
            # The bills it settled are unpaid again
            self.allocator.release_payment(
                submission, f"Payment {submission.receipt_number} rejected: {review_notes or ''}".strip(), user)
        elif was_rejected and status != ReconciliationStatus.REJECTED:
            self.db.flush()
            self.allocator.apply_credit(submission.flat_id, user)
        submission.reviewed_by = user.id
        submission.reviewed_at = datetime.utcnow()
        if review_notes is not None:
            submission.review_notes = review_notes
        self._post("online_payment_status_changed", submission, user)

    def change_online_payment_date(self, submission_id: UUID, new_date: date, reason: str, user: User,
                                   request=None) -> OnlinePaymentSubmission:
        """Correct the date a payment was received on (a day and month entered the wrong way round, say). The payment
        goes through what a rejected payment and its reinstatement go through, so everything that carries its date
        follows and nothing is edited in place: what it settled is released, its receipt voucher is cancelled (the
        books keep it, with the reason) and posted again on the new date (in the year that date falls in, with that
        year's number), and it is set off against the same bills again for the same amounts. The receipt number,
        amount and mode do not change."""
        sub = self.get_online_payment_submission(submission_id, user)
        if not sub.is_active or sub.status == ReconciliationStatus.REJECTED:
            raise HTTPException(409, "A rejected payment has no date to correct")
        check_payment_date(new_date, society_today(self.db, sub.society_id))
        old_date = sub.payment_date
        if new_date == old_date:
            return sub
        self._require_open_deposit_ledger(sub)
        with self.db.begin_nested():                           # all of it, or none of it
            self._replace_payment_on_new_date(sub, old_date, new_date, reason, user)
        self._audit(AuditAction.UPDATE, sub, "OnlinePaymentSubmission", user, request,
                    old_values={"payment_date": old_date.isoformat()},
                    new_values={"payment_date": new_date.isoformat(), "reason": reason,
                                "receipt_number": sub.receipt_number})
        self.db.commit()
        self.db.refresh(sub)
        return sub

    def edit_online_payment(self, submission_id: UUID, changes: dict, reason: str, user: User,
                            request=None) -> OnlinePaymentSubmission:
        """Correct an advance that was entered wrongly (date, amount, mode, reference, bank, notes), while none of it is
        set off against a bill. Anything but the notes is printed in the books, so changing it clears the accounting: the
        receipt voucher is cancelled (the books keep it, with the reason), a new one is posted from the corrected payment,
        and a bank payment has to be reconciled again. The receipt number does not change. One that is already set off is
        refused: its bills were paid from these figures."""
        sub = self.get_online_payment_submission(submission_id, user)
        # Locked until the end of the transaction: a bill being issued cannot set this money off while it is changing.
        self.db.query(OnlinePaymentSubmission.id).filter(OnlinePaymentSubmission.id == sub.id).with_for_update().all()
        self.db.expire(sub)
        if not sub.is_active or sub.status == ReconciliationStatus.REJECTED:
            raise HTTPException(409, "A rejected payment cannot be edited")
        live = [a for a in sub.allocations if a.is_live]
        if live:
            bills = ", ".join(a.bill.invoice_number for a in live)
            raise HTTPException(409, f"This payment is already adjusted against {bills}, so it cannot be edited. A wrong "
                                     f"date can still be corrected with Change date.")
        changes = {k: v for k, v in changes.items() if getattr(sub, k) != v}
        if not changes:
            return sub
        if "payment_date" in changes:
            check_payment_date(changes["payment_date"], society_today(self.db, sub.society_id))
        old = {k: getattr(sub, k) for k in changes}
        repost = bool(set(changes) - {"notes"})
        cash_changed = ("payment_mode" in changes
                        and (changes["payment_mode"] == PaymentMode.CASH) != (sub.payment_mode == PaymentMode.CASH))
        if repost and not cash_changed:
            self._require_open_deposit_ledger(sub)

        with self.db.begin_nested():                           # all of it, or none of it
            if repost:
                status = sub.status
                sub.status = ReconciliationStatus.REJECTED     # the same path as a rejection: cancel the voucher
                sub.review_notes = f"Payment edited: {reason}"
                self._post("online_payment_status_changed", sub, user)
                sub.status = status
            for field, value in changes.items():
                setattr(sub, field, value)
            if cash_changed:
                sub.deposit_account_id = None                  # a cash ledger cannot take a bank payment, or the reverse
                self.db.flush()
                self.db.expire(sub, ["deposit_account"])
            if repost:
                # The bank statement was agreed with the cancelled entry, so it has to be agreed again.
                sub.status = (ReconciliationStatus.RECONCILED if sub.payment_mode == PaymentMode.CASH
                              else ReconciliationStatus.PENDING)
                sub.reviewed_by = sub.reviewed_at = None
                for row in self.db.query(BankStatementEntry).filter(BankStatementEntry.matched_submission_id == sub.id):
                    row.match_status = BankStatementMatchStatus.UNMATCHED
                    row.matched_submission_id = row.matched_entry_id = None
                    row.matched_by = row.matched_at = None
            self.db.flush()
            if repost:
                self._post("post_online_payment", sub, user)
                self._require_posted(sub)
                self.allocator.apply_credit(sub.flat_id, user)  # a bill already open takes it, as for a new payment

        shown = lambda d: {k: (v.value if hasattr(v, "value") else None if v is None else str(v)) for k, v in d.items()}
        self._audit(AuditAction.UPDATE, sub, "OnlinePaymentSubmission", user, request, old_values=shown(old),
                    new_values={**shown(changes), "reason": reason, "receipt_number": sub.receipt_number})
        self.db.commit()
        self.db.refresh(sub)
        return sub

    def _replace_payment_on_new_date(self, sub, old_date: date, new_date: date, reason: str, user: User) -> None:
        why = f"Payment date corrected from {old_date:%d %b %Y} to {new_date:%d %b %Y}: {reason}"
        settled = [(a.bill, Decimal(a.amount)) for a in sub.allocations if a.is_live]
        status = sub.status
        sub.status = ReconciliationStatus.REJECTED            # the same path as a rejection: release and cancel
        self.allocator.release_payment(sub, why, user)
        sub.review_notes = why
        self._post("online_payment_status_changed", sub, user)
        sub.payment_date = new_date
        sub.status = status
        self.db.flush()
        self._post("post_online_payment", sub, user)           # all of it as the flat's advance, until set off below
        self._require_posted(sub)
        from app.modules.accounts.services.postings import AccountPostings
        postings = AccountPostings(self.db)
        for bill, amount in settled:
            take = min(amount, Decimal(bill.outstanding))
            if take > 0 and bill.bill_status in (BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE):
                alloc = self.allocator.allocate(sub, bill, take, user)
                if postings.active_voucher("online_payment", sub.id):
                    postings.post_advance_allocation(alloc, user)
        self.allocator._sync_advance(sub.flat_id, user)

    def export_online_payments_csv(self, society_id: UUID, status=None,
                                    wing_id=None, flat_id=None) -> str:
        import csv, io
        rows = self.online_payment_repo.get_by_society(
            society_id, status=status, wing_id=wing_id, flat_id=flat_id, skip=0, limit=10000)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Receipt Number", "Wing", "Flat", "Amount", "Bill No", "On Account Of", "Payment Date",
            "Payment Mode", "Transaction Ref", "Bank Name", "Status", "Recorded At", "Reviewed At", "Notes",
        ])
        for r in rows:
            writer.writerow([
                r.receipt_number,
                r.wing.name if r.wing else "",
                r.flat.flat_number if r.flat else "",
                str(r.amount), r.bill.invoice_number if r.bill else "",
                r.purpose.value.replace("_", " ").title(),
                r.payment_date.isoformat(), r.payment_mode.value,
                r.transaction_ref or "", r.bank_name or "", r.status.value,
                r.created_at.isoformat() if r.created_at else "",
                r.reviewed_at.isoformat() if r.reviewed_at else "",
                (r.notes or "").replace("\n", " "),
            ])
        return buf.getvalue()

    # ── Bank Reconciliation ──────────────────────────────────────────────────
    #
    # The other half of the loop from update_online_payment_status() above:
    # instead of a manager eyeballing a bank statement outside the app and
    # manually flipping each submission to RECONCILED, they import the
    # statement here and the system suggests matches by amount + nearby
    # date. A match is only ever applied via confirm_bank_match() — import
    # alone never changes a submission's status, so nothing about a bill's
    # paid state can be affected by a bad statement upload.

    MATCH_DATE_WINDOW_DAYS = 5

    def drop_already_imported(self, society_id: UUID, rows: List[dict], ledger_id: Optional[UUID]) -> "tuple[List[dict], int]":
        """(rows not stored yet, how many were skipped). A line is the same line when it has the same bank reference (or,
        without one, the same description), date, amount and direction, in the same bank ledger or in none (older
        imports were saved with no bank). Skipped once per stored copy, so a statement that overlaps the last one adds
        only what is new, the same file twice adds nothing, and two genuinely identical lines in one file are both kept."""
        from collections import Counter
        from app.modules.accounts.services.bank_reconciliation import statement_line_key
        if not rows:
            return [], 0
        q = self.db.query(BankStatementEntry).filter(
            BankStatementEntry.society_id == society_id, BankStatementEntry.is_active == True,  # noqa: E712
            BankStatementEntry.txn_date >= min(r["txn_date"] for r in rows),
            BankStatementEntry.txn_date <= max(r["txn_date"] for r in rows))
        q = q.filter((BankStatementEntry.bank_account_id == ledger_id) | BankStatementEntry.bank_account_id.is_(None)
                     ) if ledger_id is not None else q.filter(BankStatementEntry.bank_account_id.is_(None))
        already = Counter(statement_line_key(e.txn_date, e.amount, e.direction, e.reference, e.description)
                          for e in q.all())
        kept, skipped = [], 0
        for r in rows:
            key = statement_line_key(r["txn_date"], r["amount"], r["direction"], r.get("reference"), r.get("description"))
            if already[key] > 0:
                already[key] -= 1
                skipped += 1
                continue
            kept.append(r)
        return kept, skipped

    def import_bank_statement_csv(self, society_id: UUID, csv_text: str, user: User,
                                  include_debits: bool = False,
                                  bank_account_id: Optional[UUID] = None) -> List[BankStatementEntry]:
        assert_society_access(user, society_id)
        """Expects a header row with columns Date, Description, and either Amount or Debit / Credit columns, and
        optionally Reference (case-insensitive, any order) — a generic format the admin prepares from whatever their
        bank's own export looks like, since every bank's raw CSV differs. Date accepts YYYY-MM-DD or DD-MM-YYYY.

        With an Amount column, a positive amount is a credit and a negative one a debit. By default only credits are
        kept (resident payments are all that is reconciled against online payments); with include_debits, the
        statement's debits (cheques cleared, transfers paid out) are kept too, so they can be matched to the books'
        payments. Debit / Credit columns always give both. `bank_account_id` names the society's bank ledger the
        statement belongs to."""
        import csv, io
        from decimal import InvalidOperation

        from app.modules.accounts.services.bank_reconciliation import BankReconciliationService
        brs = BankReconciliationService(self.db)
        if bank_account_id is not None:
            brs.bank_account(society_id, bank_account_id)
        bank_account_id = brs.home_ledger_id(society_id, bank_account_id)     # the only bank ledger, when there is one
        self.skipped_duplicates = 0

        reader = csv.DictReader(io.StringIO(csv_text))
        if not reader.fieldnames:
            raise HTTPException(422, "CSV has no header row")
        columns = {f.strip().lower(): f for f in reader.fieldnames if f}
        split = "amount" not in columns and ("debit" in columns or "credit" in columns)
        missing = [c for c in ("date", "description") if c not in columns] + (
            [] if "amount" in columns or split else ["amount"])
        if missing:
            raise HTTPException(
                422,
                f"CSV missing required column(s): {', '.join(missing)}. "
                "Expected headers: Date, Description, Amount (or Debit and Credit), and optionally Reference.",
            )

        def number(raw: str, i: int, label: str) -> Decimal:
            raw = (raw or "").strip().replace(",", "")
            if not raw:
                return Decimal(0)
            try:
                return Decimal(raw)
            except InvalidOperation:
                raise HTTPException(422, f"Row {i}: unrecognized {label} {raw!r}")

        rows = []
        for i, raw in enumerate(reader, start=2):  # row 1 is the header
            date_str   = (raw.get(columns["date"]) or "").strip()
            desc       = (raw.get(columns["description"]) or "").strip()
            ref        = (raw.get(columns["reference"]) or "").strip() if "reference" in columns else ""
            amount_cells = ([raw.get(columns[c]) for c in ("debit", "credit") if c in columns] if split
                            else [raw.get(columns["amount"])])
            if not date_str and not any((c or "").strip() for c in amount_cells):
                continue  # skip blank rows
            txn_date = None
            for fmt in ("%Y-%m-%d", "%d-%m-%Y"):
                try:
                    txn_date = datetime.strptime(date_str, fmt).date()
                    break
                except ValueError:
                    continue
            if txn_date is None:
                raise HTTPException(422, f"Row {i}: unrecognized date {date_str!r} — use YYYY-MM-DD or DD-MM-YYYY")
            if split:
                debit = number(raw.get(columns["debit"]) if "debit" in columns else "", i, "debit")
                credit = number(raw.get(columns["credit"]) if "credit" in columns else "", i, "credit")
                amount, direction = (credit, "credit") if credit > 0 else (debit, "debit")
            else:
                signed = number(raw.get(columns["amount"]), i, "amount")
                amount, direction = (signed, "credit") if signed > 0 else (-signed, "debit")
            if amount <= 0:
                continue  # an empty row — nothing to reconcile against
            if direction == "debit" and not (include_debits or split):
                continue  # a withdrawal: not a resident payment
            rows.append({
                "txn_date": txn_date,
                "description": desc or "(no description)",
                "reference": ref or None,
                "amount": amount,
                "direction": direction,
                "bank_account_id": bank_account_id,
            })

        if not rows:
            raise HTTPException(422, "No valid credit rows found in the uploaded statement")
        rows, self.skipped_duplicates = self.drop_already_imported(society_id, rows, bank_account_id)
        return self.import_bank_statement(society_id, rows, user) if rows else []

    def import_bank_statement_pdf(self, society_id: UUID, statement, user: User, include_debits: bool = False,
                                  bank_account_id: Optional[UUID] = None) -> "tuple[List[BankStatementEntry], dict]":
        """Imports a bank statement PDF (any bank's layout), already read and proved against its own running balances
        and totals (see bank_statement_pdf.py). Returns the entries added and a summary the app shows.

        * The statement's account number must be the chosen bank ledger's, when the ledger has one on file; with no
          ledger chosen, the society's bank ledger carrying that number is used.
        * Credits are kept, and debits too with `include_debits` (as for a CSV).
        * A line already imported (same bank reference, or without one the same description, date, amount and
          direction, in the same ledger) is skipped, once per stored copy, so a monthly statement that overlaps the
          last one adds only what is new while identical lines inside one statement are all kept.
        """
        assert_society_access(user, society_id)
        from app.modules.accounts.services.bank_reconciliation import BankReconciliationService
        brs = BankReconciliationService(self.db)

        def digits(number: Optional[str]) -> str:
            return re.sub(r"\D", "", number or "").lstrip("0")

        def same_account(statement_number: str, ledger_number: Optional[str]) -> bool:
            """Equal numbers, ignoring spaces and leading zeros; a masked statement number (XXXXXXXX1234) matches by the
            digits it does show, when there are at least four."""
            a, b = digits(statement_number), digits(ledger_number)
            if not a or not b:
                return True                                   # one side has no number to compare: nothing to object to
            if a == b:
                return True
            masked = bool(re.search(r"[xX*]", statement_number or ""))
            shown, whole = re.sub(r"\D", "", statement_number or ""), re.sub(r"\D", "", ledger_number or "")
            return masked and len(shown) >= 4 and whole.endswith(shown)

        def last4(number: Optional[str]) -> str:               # only the last four digits are ever quoted back
            return re.sub(r"\D", "", number or "")[-4:].rjust(4, "0")

        ledger = brs.bank_account(society_id, bank_account_id) if bank_account_id is not None else None
        if ledger is None and digits(statement.account_number):
            ledger = next((a for a in brs.bank_accounts(society_id)
                           if digits(a.bank_account_number) and same_account(statement.account_number, a.bank_account_number)), None)
        if ledger is not None and not same_account(statement.account_number, ledger.bank_account_number):
            raise HTTPException(
                422, f"This statement is for the account ending {last4(statement.account_number)}, but the bank "
                     f"ledger chosen ('{ledger.name}') is the account ending {last4(ledger.bank_account_number)}. "
                     "Choose the matching bank ledger. Nothing was imported.")
        ledger_id = brs.home_ledger_id(society_id, ledger.id if ledger is not None else None)

        wanted = [r for r in statement.rows if r.direction == "credit" or include_debits]
        rows, duplicates = self.drop_already_imported(society_id, [
            {"txn_date": r.txn_date, "description": r.description[:500], "reference": r.reference, "amount": r.amount,
             "direction": r.direction, "bank_account_id": ledger_id} for r in wanted], ledger_id)
        entries = self.import_bank_statement(society_id, rows, user) if rows else []
        # the balance the statement itself closes with: what the Bank Reconciliation Statement is checked against
        proved_on = None
        balance_ledger = ledger if ledger is not None else (
            brs.bank_accounts(society_id)[0] if len(brs.bank_accounts(society_id)) == 1 else None)
        if balance_ledger is not None and statement.rows and statement.closing_balance is not None:
            last = max(r.txn_date for r in statement.rows)
            proved_on = min(max(last, statement.to_date or last), date.today())
            if proved_on >= last:
                brs.set_statement_balance(society_id, balance_ledger.id, proved_on, statement.closing_balance, user,
                                          source="pdf")
            else:
                proved_on = None
        summary = {
            "file_type": "pdf", "bank": statement.bank, "period_from": statement.from_date.isoformat() if statement.from_date else None,
            "period_to": statement.to_date.isoformat() if statement.to_date else None,
            "statement_lines": len(statement.rows), "imported": len(entries), "skipped_duplicates": duplicates,
            "skipped_debits": 0 if include_debits else sum(1 for r in statement.rows if r.direction == "debit"),
            "opening_balance": str(statement.opening_balance), "closing_balance": str(statement.closing_balance),
            "total_debits": str(statement.total_debits), "total_credits": str(statement.total_credits),
            "totals_checked": statement.printed_total_debits is not None and statement.printed_total_credits is not None,
            "balances_checked": statement.balances_checked,
            "bank_ledger": ledger.name if ledger is not None else None,
            "statement_date": proved_on.isoformat() if proved_on else None,
        }
        return entries, summary

    def import_bank_statement(self, society_id: UUID, rows: List[dict], user: User) -> List[BankStatementEntry]:
        assert_society_access(user, society_id)
        entries = []
        for row in rows:
            entry = BankStatementEntry(
                society_id=society_id, imported_by=user.id,
                txn_date=row["txn_date"], description=row["description"],
                reference=row.get("reference"), amount=row["amount"],
                direction=row.get("direction") or "credit", bank_account_id=row.get("bank_account_id"),
            )
            self.db.add(entry)
            entries.append(entry)
        self.db.flush()
        for e in entries:
            self._audit(AuditAction.CREATE, e, "BankStatementEntry", user,
                        new_values={"amount": str(e.amount), "date": e.txn_date.isoformat(),
                                    "direction": e.direction})
        self.db.commit()
        for e in entries:
            self.db.refresh(e)
        return entries

    def list_bank_statement_entries(self, society_id: UUID, match_status: Optional[BankStatementMatchStatus] = None,
                                     skip=0, limit=100) -> List[BankStatementEntry]:
        return self.bank_statement_repo.get_by_society(society_id, match_status=match_status, skip=skip, limit=limit)

    def get_bank_statement_entry(self, entry_id: UUID) -> BankStatementEntry:
        e = self.bank_statement_repo.get(entry_id)
        if not e: raise HTTPException(404, "Bank statement entry not found")
        return e

    def suggest_matches(self, entry_id: UUID, user: Optional[User] = None) -> List[OnlinePaymentSubmission]:
        """Candidate PENDING submissions for this entry: same society, exact
        amount match, payment_date within MATCH_DATE_WINDOW_DAYS of the
        statement date. Amount must match exactly — reconciliation is not
        the place to guess at partial/rounded amounts."""
        from datetime import timedelta
        entry = self.get_bank_statement_entry(entry_id)
        if user is not None:
            assert_society_access(user, entry.society_id)
        if entry.direction != "credit":
            return []                  # a payment the bank made is never a resident's payment
        window_start = entry.txn_date - timedelta(days=self.MATCH_DATE_WINDOW_DAYS)
        window_end   = entry.txn_date + timedelta(days=self.MATCH_DATE_WINDOW_DAYS)
        return self.db.query(OnlinePaymentSubmission).filter(
            OnlinePaymentSubmission.society_id==entry.society_id,
            OnlinePaymentSubmission.status==ReconciliationStatus.PENDING,
            OnlinePaymentSubmission.amount==entry.amount,
            OnlinePaymentSubmission.payment_date>=window_start,
            OnlinePaymentSubmission.payment_date<=window_end,
            OnlinePaymentSubmission.is_active==True,
        ).order_by(OnlinePaymentSubmission.payment_date.asc()).all()

    def confirm_bank_match(self, entry_id: UUID, submission_id: UUID, user: User) -> BankStatementEntry:
        entry = self.get_bank_statement_entry(entry_id)
        assert_society_access(user, entry.society_id)
        if entry.match_status != BankStatementMatchStatus.UNMATCHED:
            raise HTTPException(409, f"Entry is already {entry.match_status.value}")
        if entry.direction != "credit":
            raise HTTPException(422, "Only money the bank received can be matched to a resident's payment")
        submission = self.get_online_payment_submission(submission_id, user)
        if submission.society_id != entry.society_id:
            raise HTTPException(400, "Payment submission belongs to a different society")
        if submission.status != ReconciliationStatus.PENDING:
            raise HTTPException(409, f"Payment is already {submission.status.value}, not pending")
        if submission.amount != entry.amount:
            raise HTTPException(422, "Amount mismatch between bank entry and payment submission")

        now = datetime.utcnow()
        entry.match_status = BankStatementMatchStatus.MATCHED
        entry.matched_submission_id = submission.id
        entry.matched_by = user.id
        entry.matched_at = now

        submission.status = ReconciliationStatus.RECONCILED
        submission.reviewed_by = user.id
        submission.reviewed_at = now
        # The money is in the bank: the same line of the books is cleared on the bank reconciliation statement
        from app.modules.accounts.services.bank_reconciliation import BankReconciliationService
        account_id = BankReconciliationService(self.db).clear_for_source(
            "online_payment", submission.id, entry.txn_date, user)
        if entry.bank_account_id is None:
            entry.bank_account_id = account_id

        self._audit(AuditAction.UPDATE, entry, "BankStatementEntry", user,
                    new_values={"matched_submission": submission.receipt_number, "amount": str(entry.amount)})
        self.db.commit()
        self.db.refresh(entry)
        return entry

    def ignore_bank_entry(self, entry_id: UUID, reason: Optional[str], user: User) -> BankStatementEntry:
        entry = self.get_bank_statement_entry(entry_id)
        assert_society_access(user, entry.society_id)
        if entry.match_status != BankStatementMatchStatus.UNMATCHED:
            raise HTTPException(409, f"Entry is already {entry.match_status.value}")
        entry.match_status = BankStatementMatchStatus.IGNORED
        entry.ignore_reason = reason
        entry.matched_by = user.id
        entry.matched_at = datetime.utcnow()
        self._audit(AuditAction.UPDATE, entry, "BankStatementEntry", user,
                    new_values={"ignored": True, "reason": reason})
        self.db.commit()
        self.db.refresh(entry)
        return entry

    def generate_online_payment_receipt_pdf(self, submission_id: UUID) -> bytes:
        return generate_payment_receipt_pdf(self.get_online_payment_submission(submission_id))

    def get_payment_by_receipt_number(self, receipt_number: str, society_id: Optional[UUID] = None):
        """The payment a receipt number belongs to — a PaymentReceipt, or an
        OnlinePaymentSubmission from the Record Payment form. Receipt numbers run per society (every society has an
        RCP-2026-00001), so a society-confined caller's lookup is confined to their own society."""
        r = self.db.query(PaymentReceipt).filter(PaymentReceipt.receipt_number == receipt_number)
        o = self.db.query(OnlinePaymentSubmission).filter(OnlinePaymentSubmission.receipt_number == receipt_number)
        if society_id is not None:
            r = r.filter(PaymentReceipt.society_id == society_id)
            o = o.filter(OnlinePaymentSubmission.society_id == society_id)
        payment = r.first() or o.first()
        if not payment:
            raise HTTPException(404, "Receipt not found")
        return payment

    def generate_receipt_pdf(self, payment) -> bytes:
        return generate_payment_receipt_pdf(payment)
