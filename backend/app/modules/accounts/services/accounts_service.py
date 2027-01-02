"""
AccountsService — the society's books: chart of accounts, vouchers,
balances, ledger statements and the members' (flat-wise) ledger.

Balances are signed debit-positive throughout: a positive balance is a
debit (Dr) balance, a negative one a credit (Cr) balance. Cancelled
vouchers never count.

A voucher the society entered (not one the app posted) can be corrected or
cancelled while its year is open; each correction keeps the earlier version
in VoucherRevision.

Closed financial years are locked: no voucher can be entered in them,
corrected or cancelled. Automatic postings dated in a closed year are made
on the first day of the next open year, and a posting of a closed year whose
bill or payment is later cancelled is reversed in the open year.
"""
from dataclasses import dataclass
from datetime import date, datetime
from app.utils.local_time import society_today
from app.utils.date_sanity import check_voucher_date
from decimal import Decimal
from typing import Dict, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import inspect
from sqlalchemy import exists, func, not_, or_
from sqlalchemy.orm import Session, aliased, joinedload, selectinload

from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.user import User
from app.models.wing import Wing
from app.modules.accounts.models.accounts import (
    DEBIT_NATURES, MANUAL_VOUCHER_TYPES, VOUCHER_TYPES, Account, AccountGroup, FinancialYearClosing, Voucher,
    VoucherEntry, VoucherRevision,
)
from app.modules.accounts.services.chart_of_accounts import seed_chart_of_accounts
from app.modules.accounts.models.entities import EntityAccount
from app.modules.accounts.services.entities import AccountingEntityService
from app.modules.billing.models.billing import MaintenanceElement, MaintenanceSettings
from app.services.audit_service import AuditService
from app.modules.vendor.services.work_orders import inr
from app.utils.auto_code import next_number_code

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def money(v) -> Decimal:
    return Decimal(str(v if v is not None else 0)).quantize(CENT)


def fiscal_year_start(d: date) -> date:
    """Indian financial year: 1 April to 31 March."""
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


def fiscal_year(d: date) -> str:
    """'2026-27' for any date from 1 Apr 2026 to 31 Mar 2027."""
    start = fiscal_year_start(d).year
    return f"{start}-{str(start + 1)[-2:]}"


def fiscal_year_bounds(fy: str) -> tuple:
    """(1 April, 31 March) of '2026-27'."""
    try:
        start = int(fy.split("-")[0])
        if len(fy) != 7 or fy[4] != "-" or fy[5:] != str(start + 1)[-2:]:
            raise ValueError
    except (ValueError, IndexError):
        raise HTTPException(422, "Financial year must look like 2026-27")
    return date(start, 4, 1), date(start + 1, 3, 31)


def previous_fiscal_year(fy: str) -> str:
    start = int(fy[:4]) - 1
    return f"{start}-{str(start + 1)[-2:]}"


def live_posting():
    """A voucher still in effect for its source: neither cancelled nor
    reversed in a later year."""
    return (Voucher.is_cancelled == False) & Voucher.reversed_at.is_(None) & (Voucher.approval_status == "approved")  # noqa: E712


def signed_opening(account: Account) -> Decimal:
    amt = money(account.opening_balance)
    return amt if account.opening_type == "dr" else -amt


def dr_cr(balance: Decimal) -> dict:
    """{'amount': '1500.00', 'type': 'Dr'} for a signed balance."""
    balance = money(balance)
    return {"amount": str(abs(balance)), "type": "Dr" if balance >= 0 else "Cr"}


@dataclass
class Line:
    account: Account
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    flat_id: Optional[UUID] = None
    vendor_id: Optional[UUID] = None
    entity_account_id: Optional[UUID] = None
    narration: Optional[str] = None


# What the app posts for the members (flat owners and tenants); everything else is the society's own running.
MEMBER_VOUCHER_SOURCES = (
    "maintenance_bill", "payment_receipt", "online_payment", "advance_allocation",
    "amenity_deposit", "amenity_deposit_refund", "amenity_booking", "amenity_booking_extra", "parking_violation",
    "shifting_payment", "credit_note",
)

# Vouchers the app posts that can still wait for approval, and so are approved or rejected here. Editing and
# cancelling them stays with the document they came from.
APPROVABLE_SOURCES = ("shifting_payment",)


def voucher_scope(voucher: Voucher) -> str:
    """"members" for a voucher about the residents' flats, "society" for the society's own: vendors, salaries, the
    bank, repairs, year-end. Same rule as `AccountsService.member_voucher_clause`."""
    if voucher.source_type in MEMBER_VOUCHER_SOURCES or any(e.flat_id for e in voucher.entries):
        return "members"
    return "society"


class AccountsService:

    def __init__(self, db: Session):
        self.db = db
        self._charts: Dict[UUID, Dict[str, Account]] = {}
        self._closed: Dict[UUID, set] = {}

    def _audit(self, action, entity, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="accounts",
                         entity_id=str(entity.id), entity_type=type(entity).__name__,
                         user=user, request=request, **kw)

    # ── Closed years ──────────────────────────────────────────────────────────

    def closed_years(self, society_id: UUID) -> set:
        """Financial years ('2025-26') whose books are closed."""
        if society_id not in self._closed:
            self._closed[society_id] = {fy for (fy,) in self.db.query(FinancialYearClosing.fiscal_year).filter(
                FinancialYearClosing.society_id == society_id, FinancialYearClosing.reopened_at.is_(None),
                FinancialYearClosing.is_active == True)}  # noqa: E712
        return self._closed[society_id]

    def forget_closed_years(self, society_id: UUID) -> None:
        self._closed.pop(society_id, None)

    def is_closed(self, society_id: UUID, d: date) -> bool:
        return fiscal_year(d) in self.closed_years(society_id)

    def open_posting_date(self, society_id: UUID, d: date) -> date:
        """`d`, or — when its year's books are closed — the first day of the
        next year that is open."""
        while self.is_closed(society_id, d):
            d = date(fiscal_year_start(d).year + 1, 4, 1)
        return d

    def assert_open(self, society_id: UUID, d: date) -> None:
        if self.is_closed(society_id, d):
            raise HTTPException(409, f"The books for FY {fiscal_year(d)} are closed — "
                                     "enter it in the current year, or reopen that year first")

    # ── Chart of accounts ─────────────────────────────────────────────────────

    def ensure_chart(self, society_id: UUID) -> Dict[str, Account]:
        """{system_key: Account} — seeding the standard chart the first time
        a society's books are opened."""
        if society_id not in self._charts:
            accounts = {a.system_key: a for a in self.db.query(Account).filter(
                Account.society_id == society_id, Account.system_key.isnot(None)).all()}
            if not accounts:
                settings = self.db.query(MaintenanceSettings).filter(
                    MaintenanceSettings.society_id == society_id).first()
                accounts = seed_chart_of_accounts(self.db, society_id, settings)
            self._charts[society_id] = accounts
        return self._charts[society_id]

    def system_account(self, society_id: UUID, key: str) -> Account:
        chart = self.ensure_chart(society_id)
        if key not in chart:  # a standard ledger added after this society's chart was seeded
            settings = self.db.query(MaintenanceSettings).filter(
                MaintenanceSettings.society_id == society_id).first()
            chart.update(seed_chart_of_accounts(self.db, society_id, settings))
        return chart[key]

    def default_bank(self, society_id: UUID) -> Account:
        self.ensure_chart(society_id)
        bank = self.db.query(Account).filter(
            Account.society_id == society_id, Account.is_default_bank == True,
            Account.is_bank == True, Account.is_active == True,
        ).order_by(Account.created_at).first()
        return bank or self.system_account(society_id, "bank")

    def resolve_cash_bank(self, society_id: UUID, is_cash: bool, account_id: Optional[UUID] = None) -> Account:
        """The ledger money goes into or comes out of: the one chosen — which must be a cash ledger for cash and a bank
        ledger for anything else — else cash in hand, or the default bank."""
        if account_id is None:
            return self.system_account(society_id, "cash") if is_cash else self.default_bank(society_id)
        account = self.db.query(Account).filter(Account.id == account_id).first()
        if not account or account.society_id != society_id or not account.is_active or not account.is_cash_or_bank:
            raise HTTPException(422, "Choose a cash or bank ledger of this society")
        if is_cash != bool(account.is_cash):
            raise HTTPException(422, "Cash goes through a cash ledger, and any other payment through a bank ledger")
        return account

    def list_groups(self, society_id: UUID) -> List[AccountGroup]:
        self.ensure_chart(society_id)
        return self.db.query(AccountGroup).filter(
            AccountGroup.society_id == society_id, AccountGroup.is_active == True,
        ).order_by(AccountGroup.sort_order, AccountGroup.name).all()

    def list_accounts(self, society_id: UUID, include_inactive: bool = False) -> List[Account]:
        self.ensure_chart(society_id)
        q = self.db.query(Account).options(joinedload(Account.group)).filter(Account.society_id == society_id)
        if not include_inactive:
            q = q.filter(Account.is_active == True)
        return q.order_by(Account.code, Account.name).all()

    def get_account(self, account_id: UUID) -> Account:
        a = self.db.query(Account).filter(Account.id == account_id).first()
        if not a:
            raise HTTPException(404, "Ledger not found")
        return a

    def _group_for(self, society_id: UUID, group_id: UUID) -> AccountGroup:
        g = self.db.query(AccountGroup).filter(AccountGroup.id == group_id).first()
        if not g or g.society_id != society_id:
            raise HTTPException(422, "Account group not found in this society")
        return g

    def _name_free(self, society_id: UUID, name: str, exclude_id: Optional[UUID] = None) -> None:
        q = self.db.query(Account).filter(Account.society_id == society_id,
                                          func.lower(Account.name) == name.strip().lower())
        if exclude_id:
            q = q.filter(Account.id != exclude_id)
        if q.first():
            raise HTTPException(409, f"A ledger named '{name.strip()}' already exists")

    def _clear_default_bank(self, society_id: UUID, keep: Account) -> None:
        for other in self.db.query(Account).filter(Account.society_id == society_id,
                                                   Account.is_default_bank == True, Account.id != keep.id):
            other.is_default_bank = False

    def _check_opening(self, society_id: UUID, nature: str, amount, changing: bool) -> None:
        """Income and expenditure ledgers start every year at nil — a
        surplus brought forward belongs on the Income & Expenditure Account
        ledger. Opening balances are fixed once a year's books are closed,
        since every later year is built on them."""
        if money(amount) and nature in ("income", "expense"):
            raise HTTPException(422, "Income and expenditure ledgers have no opening balance — put the surplus "
                                     "brought forward on the Income & Expenditure Account ledger")
        if changing and self.closed_years(society_id):
            raise HTTPException(409, "Opening balances can't change once a year's books are closed")

    def _element_for(self, society_id: UUID, nature: str, element_id) -> Optional[UUID]:
        """The maintenance element an expense ledger counts towards (its spend
        feeds that element's budget); it must be this society's, and only an
        expense ledger has one."""
        if not element_id:
            return None
        if nature != "expense":
            raise HTTPException(422, "Only an expense ledger can count towards a maintenance element")
        element = self.db.get(MaintenanceElement, element_id)
        if element is None or element.society_id != society_id:
            raise HTTPException(422, "Maintenance element not found in this society")
        return element.id

    def create_account(self, data: dict, user: User) -> Account:
        society_id = data["society_id"]
        self.ensure_chart(society_id)
        group = self._group_for(society_id, data["group_id"])
        self._check_opening(society_id, group.nature, data.get("opening_balance"),
                            changing=bool(money(data.get("opening_balance"))))
        if not (data.get("name") or "").strip():
            raise HTTPException(422, "Give the ledger a name")
        self._name_free(society_id, data["name"])
        if data.get("is_bank") and data.get("is_cash"):
            raise HTTPException(422, "A ledger is either a cash or a bank account, not both")
        if (data.get("is_bank") or data.get("is_cash")) and group.nature != "asset":
            raise HTTPException(422, "Cash and bank ledgers belong under an asset group")
        account = Account(
            society_id=society_id, group_id=group.id, name=data["name"].strip(),
            code=(data.get("code") or "").strip() or self._next_account_code(society_id, group),
            description=data.get("description"),
            opening_balance=money(data.get("opening_balance")), opening_type=data.get("opening_type") or (
                "dr" if group.nature in DEBIT_NATURES else "cr"),
            is_cash=bool(data.get("is_cash")), is_bank=bool(data.get("is_bank")),
            is_default_bank=bool(data.get("is_bank") and data.get("is_default_bank")),
            bank_name=data.get("bank_name"), bank_account_number=data.get("bank_account_number"),
            bank_ifsc=data.get("bank_ifsc"), bank_branch=data.get("bank_branch"),
            sort_order=9000,
            maintenance_element_id=self._element_for(society_id, group.nature, data.get("maintenance_element_id")),
        )
        self.db.add(account)
        self.db.flush()
        if account.is_default_bank:
            self._clear_default_bank(society_id, account)
        self._audit(AuditAction.CREATE, account, user, new_values={"name": account.name, "group": group.name})
        self.db.commit()
        self.db.refresh(account)
        return account

    def _next_account_code(self, society_id: UUID, group: AccountGroup) -> Optional[str]:
        """The code a new ledger gets when none is given: the next number in its group, or — when the group
        has no numbered ledger yet — the next after the highest in the same kind of group. Never one in use."""
        in_group = [c for (c,) in self.db.query(Account.code).filter(
            Account.society_id == society_id, Account.group_id == group.id)]
        code = next_number_code(in_group)
        if code is None:
            same_nature = [c for (c,) in self.db.query(Account.code).join(
                AccountGroup, AccountGroup.id == Account.group_id).filter(
                Account.society_id == society_id, AccountGroup.nature == group.nature)]
            code = next_number_code(same_nature)
        if code is None:
            return None
        used = {c for (c,) in self.db.query(Account.code).filter(Account.society_id == society_id)}
        while code in used:
            code = str(int(code) + 1)
        return code

    def update_account(self, account_id: UUID, data: dict, user: User) -> Account:
        account = self.get_account(account_id)
        if "name" in data and data["name"]:
            self._name_free(account.society_id, data["name"], exclude_id=account.id)
            account.name = data["name"].strip()
        if "group_id" in data and data["group_id"] and data["group_id"] != account.group_id:
            if account.is_system:
                raise HTTPException(409, "A standard ledger stays in its group")
            account.group_id = self._group_for(account.society_id, data["group_id"]).id
            if self._group_for(account.society_id, account.group_id).nature != "expense":
                account.maintenance_element_id = None
        if "maintenance_element_id" in data:
            nature_now = self._group_for(account.society_id, account.group_id).nature
            account.maintenance_element_id = self._element_for(
                account.society_id, nature_now, data["maintenance_element_id"])
        for field in ("code", "description", "bank_name", "bank_account_number", "bank_ifsc", "bank_branch"):
            if field in data:
                setattr(account, field, data[field])
        new_amount = (money(data["opening_balance"]) if data.get("opening_balance") is not None
                      else money(account.opening_balance))
        nature = self._group_for(account.society_id, account.group_id).nature
        new_type = (data["opening_type"] if data.get("opening_type") in ("dr", "cr")
                    else account.opening_type if money(account.opening_balance)
                    else "dr" if nature in DEBIT_NATURES else "cr")   # a new balance sits on the ledger's usual side
        changing = new_amount != money(account.opening_balance) or bool(
            new_amount and new_type != account.opening_type)
        self._check_opening(account.society_id, nature, new_amount, changing)
        account.opening_balance, account.opening_type = new_amount, new_type
        if data.get("is_default_bank"):
            if not account.is_bank:
                raise HTTPException(422, "Only a bank ledger can be the default bank")
            account.is_default_bank = True
            self._clear_default_bank(account.society_id, account)
        if "is_active" in data and data["is_active"] is not None:
            if not data["is_active"] and account.is_system:
                raise HTTPException(409, "Standard ledgers can't be deactivated")
            account.is_active = data["is_active"]
        self._audit(AuditAction.UPDATE, account, user,
                    new_values={k: str(v) for k, v in data.items() if v is not None})
        self.db.commit()
        self.db.refresh(account)
        return account

    # ── Vouchers ──────────────────────────────────────────────────────────────

    def _next_number(self, society_id: UUID, voucher_type: str, voucher_date: date) -> str:
        prefix = VOUCHER_TYPES[voucher_type][0]
        fy = fiscal_year(voucher_date)
        n = self.db.query(func.count(Voucher.id)).filter(
            Voucher.society_id == society_id, Voucher.voucher_type == voucher_type,
            Voucher.fiscal_year == fy).scalar() + 1
        while True:
            number = f"{prefix}/{fy}/{n:04d}"
            if not self.db.query(Voucher.id).filter(Voucher.society_id == society_id,
                                                    Voucher.voucher_number == number).first():
                return number
            n += 1

    def vendor_in_society(self, vendor_id: Optional[UUID], society_id: UUID):
        """The Vendor Master entry `vendor_id`, which must be an active vendor of this society (None: no vendor)."""
        if not vendor_id:
            return None
        from app.modules.vendor.models.vendor import Vendor
        vendor = self.db.query(Vendor).filter(
            Vendor.id == vendor_id, Vendor.society_id == society_id, Vendor.is_active.is_(True)).first()
        if not vendor:
            raise HTTPException(422, "Vendor not found in this society")
        return vendor

    def build_voucher(self, society_id: UUID, voucher_type: str, voucher_date: date, lines: List[Line], *,
                      narration: Optional[str] = None, reference: Optional[str] = None,
                      vendor_id: Optional[UUID] = None,
                      source_type: Optional[str] = None, source_id: Optional[UUID] = None,
                      reversal_of_id: Optional[UUID] = None, user: Optional[User] = None,
                      approval_status: str = "approved", approval_note: Optional[str] = None) -> Voucher:
        """Validate that `lines` balance and record the voucher (flushed, not
        committed)."""
        lines, total = self._balanced(society_id, lines)
        if voucher_type != "closing":
            self.assert_open(society_id, voucher_date)
        if voucher_type != "closing" and reversal_of_id is None:
            # a new posting never lands on a closed ledger (the mirror image that reverses a voucher may: the books
            # it undoes are already there)
            closed = sorted({l.account.name for l in lines if not l.account.is_active})
            if closed:
                raise HTTPException(422, f"The ledger {', '.join(repr(n) for n in closed)} is closed. Reopen it in the "
                                         f"Chart of Accounts before posting to it.")

        voucher = Voucher(
            society_id=society_id, voucher_type=voucher_type,
            voucher_number=self._next_number(society_id, voucher_type, voucher_date),
            voucher_date=voucher_date, fiscal_year=fiscal_year(voucher_date), amount=total,
            narration=narration, reference=reference, vendor_id=vendor_id,
            source_type=source_type, source_id=source_id,
            reversal_of_id=reversal_of_id, created_by=user.id if user else None,
            approval_status=approval_status,
            submitted_at=datetime.utcnow() if approval_status == "pending" else None,
            submitted_by=user.id if approval_status == "pending" and user else None,
            approval_note=approval_note,
        )
        self._set_entries(voucher, lines)
        self.db.add(voucher)
        self.db.flush()
        return voucher

    def _entity_account_id(self, society_id: UUID, line: Line) -> Optional[UUID]:
        if line.entity_account_id:
            entity_account = self.db.query(EntityAccount).filter(
                EntityAccount.id == line.entity_account_id,
                EntityAccount.society_id == society_id,
                EntityAccount.is_active.is_(True),
            ).first()
            return entity_account.id
        if not line.flat_id and not line.vendor_id:
            return None
        entities = AccountingEntityService(self.db)
        if line.flat_id:
            flat = self._flat_in_society(line.flat_id, society_id)
            control = self.system_account(society_id, "members_dues")
            return entities.ensure_flat_member(flat, control).id
        from app.modules.vendor.models.vendor import Vendor
        vendor = self.db.query(Vendor).filter(
            Vendor.id == line.vendor_id, Vendor.society_id == society_id, Vendor.is_active.is_(True)
        ).first()
        if not vendor:
            raise HTTPException(422, "Vendor not found in this society")
        control = self.system_account(society_id, "sundry_creditors")
        return entities.ensure_vendor(vendor, control).id

    def _set_entries(self, voucher: Voucher, lines: List[Line]) -> None:
        for i, l in enumerate(lines):
            voucher.entries.append(VoucherEntry(
                account_id=l.account.id, line_no=i + 1, debit=l.debit, credit=l.credit,
                flat_id=l.flat_id, vendor_id=l.vendor_id,
                entity_account_id=self._entity_account_id(voucher.society_id, l),
                narration=l.narration,
            ))

    @staticmethod
    def _balanced(society_id: UUID, lines: List[Line]) -> tuple:
        """The non-zero lines and their total, once checked: at least two,
        each a debit or a credit of a positive amount, all in this society,
        debits equal to credits."""
        lines = [l for l in lines if money(l.debit) or money(l.credit)]
        if len(lines) < 2:
            raise HTTPException(422, "A voucher needs at least one debit and one credit line")
        # Ledgers the session has to read again (after a commit) are read together, not one per line
        stale = [inspect(l.account) for l in lines if inspect(l.account).expired]
        if len(stale) > 1:
            stale[0].session.query(Account).filter(Account.id.in_([a.identity[0] for a in stale])).all()
        for l in lines:
            l.debit, l.credit = money(l.debit), money(l.credit)
            if l.debit < 0 or l.credit < 0 or (l.debit and l.credit):
                raise HTTPException(422, "Each line is either a debit or a credit, of a positive amount")
            if l.account.society_id != society_id:
                raise HTTPException(422, "Ledger belongs to a different society")
        total_dr = sum((l.debit for l in lines), ZERO)
        total_cr = sum((l.credit for l in lines), ZERO)
        if total_dr != total_cr:
            raise HTTPException(422, f"Debits (₹{total_dr}) and credits (₹{total_cr}) must be equal")
        return lines, total_dr

    def _flat_in_society(self, flat_id: UUID, society_id: UUID) -> Flat:
        flat = (self.db.query(Flat).join(Wing, Wing.id == Flat.wing_id)
                .filter(Flat.id == flat_id, Wing.society_id == society_id).first())
        if not flat:
            raise HTTPException(422, "Flat not found in this society")
        return flat

    def create_manual_voucher(self, data: dict, user: User, request=None, *, keep_pending: bool = False,
                              approval_note: Optional[str] = None) -> Voucher:
        """Receipt, Payment, Journal or Contra entered by the society. The
        usual rules: a Receipt brings money into cash/bank (debit cash/bank,
        credit the rest), a Payment takes it out (credit cash/bank, debit the
        rest), a Contra moves it between cash and bank only, and a Journal
        never touches cash or bank.

        `keep_pending` (used for entries the Accounts Agent drafts): the voucher is always saved as pending, whatever
        its type and whatever the society's auto-approval setting, so it counts in the books only after someone
        approves it through the normal approval (maker-checker applies)."""
        society_id, vtype = data["society_id"], data["voucher_type"]
        if vtype not in MANUAL_VOUCHER_TYPES:
            raise HTTPException(422, f"Voucher type must be one of: {', '.join(MANUAL_VOUCHER_TYPES)}")
        check_voucher_date(data["voucher_date"], society_today(self.db, society_id))      # a typo year is not posted
        lines = self._manual_lines(society_id, vtype, data["entries"])
        vendor = self.vendor_in_society(data.get("vendor_id"), society_id)
        if vendor and vtype != "payment":
            raise HTTPException(422, "Only a payment can be made to a vendor")
        entry_only = self.is_entry_only(user)           # the accounts data-entry person: every voucher waits for the Treasurer
        requires_approval = keep_pending or entry_only or vtype in ("payment", "journal")
        posts_directly = (not keep_pending and requires_approval and vtype == "payment"
                          and self._posts_without_second_approver(society_id, user))
        voucher = self.build_voucher(
            society_id, vtype, data["voucher_date"], lines,
            narration=data.get("narration"), reference=data.get("reference"),
            vendor_id=vendor.id if vendor else None, user=user,
            approval_status="pending" if requires_approval and not posts_directly else "approved",
            approval_note=(approval_note if keep_pending and approval_note else
                           "Entered by accounts data entry: waiting for the Committee Treasurer to approve"
                           if entry_only else
                           "Posted directly: this society lets admin / committee payments skip the second approval"
                           if posts_directly else
                           "Manual voucher submitted for committee/admin approval" if requires_approval else None),
        )
        if posts_directly:
            voucher.approved_at, voucher.approved_by = datetime.utcnow(), user.id
        self._audit(AuditAction.CREATE, voucher, user, request,
                    new_values={"number": voucher.voucher_number, "amount": str(voucher.amount)})
        self.db.commit()
        self.db.refresh(voucher)
        return voucher

    def _posts_without_second_approver(self, society_id: UUID, user: User) -> bool:
        """The society has chosen (Maintenance rules) that a payment entered by someone who could approve it
        themselves is posted as approved at once."""
        from app.core.dependencies import _user_has_permission
        from app.modules.billing.models.billing import MaintenanceSettings
        if user is None or not _user_has_permission(user, "admin_committee"):
            return False
        st = self.db.query(MaintenanceSettings.auto_approve_admin_expenses).filter(
            MaintenanceSettings.society_id == society_id).first()
        return bool(st and st[0])

    def other_approver_exists(self, society_id: UUID, user_id: UUID, also_excluding=()) -> bool:
        """Is there an active admin or committee member besides `user_id` who could approve a voucher? `also_excluding`
        leaves out people who cannot count as the independent approver (those who prepared the thing being approved)."""
        from app.models.permission import Permission, RolePermission
        from app.models.user import UserRole
        return (self.db.query(User.id)
                .join(UserRole, UserRole.user_id == User.id)
                .join(RolePermission, RolePermission.role_id == UserRole.role_id)
                .join(Permission, Permission.id == RolePermission.permission_id)
                .filter(User.society_id == society_id, User.is_active == True,  # noqa: E712
                        Permission.code == "admin_committee", User.id != user_id,
                        User.id.notin_([i for i in also_excluding if i]))
                .first()) is not None

    # ── The accounts data-entry person ────────────────────────────────────────
    TREASURER_ROLE = "Committee Treasurer"
    TREASURER_ONLY = ("Entries made by accounts data entry are approved by the Committee Treasurer only")

    @staticmethod
    def is_entry_only(user) -> bool:
        """Holds the accounts data-entry permission without being admin or committee."""
        from app.core.dependencies import _user_has_permission
        return (user is not None and _user_has_permission(user, "accounts_entry")
                and not _user_has_permission(user, "admin_committee"))

    def entered_by_accounts_entry(self, voucher: Voucher) -> bool:
        creator = self.db.get(User, voucher.created_by) if voucher.created_by else None
        return creator is not None and self.is_entry_only(creator)

    def active_treasurer_exists(self, society_id: UUID) -> bool:
        from app.models.role import Role
        from app.models.user import UserRole
        return (self.db.query(User.id).join(UserRole, UserRole.user_id == User.id)
                .join(Role, Role.id == UserRole.role_id)
                .filter(User.society_id == society_id, User.is_active == True,  # noqa: E712
                        Role.name == self.TREASURER_ROLE).first()) is not None

    def treasurer_may_decide(self, society_id: UUID, user: User) -> bool:
        """Who may approve or reject an accounts-entry person's voucher: the Committee Treasurer; or, only while the
        society has no active Committee Treasurer, the Society Admin (so those entries never get stuck)."""
        from app.core.dependencies import _user_has_permission
        if self.TREASURER_ROLE in {ur.role.name for ur in user.user_roles if ur.role}:
            return True
        return _user_has_permission(user, "admin") and not self.active_treasurer_exists(society_id)

    def _assert_treasurer_decides(self, voucher: Voucher, user: User) -> None:
        if self.entered_by_accounts_entry(voucher) and not self.treasurer_may_decide(voucher.society_id, user):
            raise HTTPException(403, self.TREASURER_ONLY)

    def assert_entry_may_change(self, voucher: Voucher, user: User) -> None:
        """An accounts-entry person corrects, and files documents on, only their own vouchers, and only until the
        Treasurer has decided on them."""
        if voucher.created_by != user.id:
            raise HTTPException(403, "You can change only the entries you made")
        if voucher.approval_status not in ("pending", "rejected"):
            raise HTTPException(403, "This entry has been approved: ask the Treasurer or a manager to change it")

    def can_approve(self, voucher: Voucher, user: User, others_exist: Optional[bool] = None) -> bool:
        """Maker and checker are two people: whoever entered a voucher does not approve it, unless nobody else in
        the society can (then the approval says so). An accounts-entry person's vouchers are the Treasurer's to decide."""
        if self.entered_by_accounts_entry(voucher):
            return self.treasurer_may_decide(voucher.society_id, user)
        if voucher.created_by != user.id:
            return True
        if others_exist is None:
            others_exist = self.other_approver_exists(voucher.society_id, user.id)
        return not others_exist

    def approve_manual_voucher(self, voucher_id: UUID, user: User, note: Optional[str] = None) -> Voucher:
        voucher = self.get_voucher(voucher_id)
        self._assert_decidable(voucher, "approve")
        if voucher.approval_status != "pending":
            raise HTTPException(409, "Voucher is not pending approval")
        self._assert_treasurer_decides(voucher, user)
        if not self.can_approve(voucher, user):
            raise HTTPException(403, "The person who entered a voucher can't approve it: another admin or "
                                     "committee member must")
        if voucher.created_by == user.id:
            note = ((note + " · ") if note else "") + "Approved by the person who entered it: no other approver in the society"
        voucher.approval_status = "approved"
        voucher.approved_at = datetime.utcnow()
        voucher.approved_by = user.id
        voucher.approval_note = note or voucher.approval_note
        self._audit(AuditAction.UPDATE, voucher, user, new_values={"approval_status": "approved", "approval_note": voucher.approval_note})
        self.db.commit()
        self.db.refresh(voucher)
        return voucher

    def approve_pending_payments(self, society_id: UUID, user: User, date_from: Optional[date] = None,
                                 date_to: Optional[date] = None) -> dict:
        """Approve, in one go, every payment voucher waiting for approval (optionally only those dated within
        date_from..date_to). The same rule as approving one by one applies: a voucher the caller entered is left
        for another admin or committee member when there is one. Returns what was approved and what was left."""
        q = (self.db.query(Voucher).filter(
            Voucher.society_id == society_id, Voucher.approval_status == "pending",
            Voucher.is_cancelled == False,  # noqa: E712
            Voucher.source_type.is_(None), Voucher.reversal_of_id.is_(None), Voucher.voucher_type == "payment"))
        if date_from:
            q = q.filter(Voucher.voucher_date >= date_from)
        if date_to:
            q = q.filter(Voucher.voucher_date <= date_to)
        rows = q.order_by(Voucher.voucher_date, Voucher.created_at).all()
        others = self.other_approver_exists(society_id, user.id) if rows else False
        approved, left_own, amount = 0, 0, ZERO
        for v in rows:
            if not self.can_approve(v, user, others):
                left_own += 1
                continue
            note = "Approved in bulk" + ("" if v.created_by != user.id else
                                         " by the person who entered it: no other approver in the society")
            v.approval_status, v.approved_at, v.approved_by, v.approval_note = "approved", datetime.utcnow(), user.id, note
            self._audit(AuditAction.UPDATE, v, user, new_values={"approval_status": "approved", "approval_note": note})
            approved += 1
            amount += money(v.amount or 0)
        self.db.commit()
        return {"approved": approved, "left_for_another_approver": left_own, "amount": str(amount)}

    def reject_manual_voucher(self, voucher_id: UUID, user: User, reason: str) -> Voucher:
        voucher = self.get_voucher(voucher_id)
        self._assert_decidable(voucher, "reject")
        if voucher.approval_status != "pending":
            raise HTTPException(409, "Voucher is not pending approval")
        self._assert_treasurer_decides(voucher, user)
        voucher.approval_status = "rejected"
        voucher.approval_note = reason
        self._audit(AuditAction.UPDATE, voucher, user, new_values={"approval_status": "rejected", "approval_note": reason})
        self.db.commit()
        self.db.refresh(voucher)
        return voucher

    def _assert_decidable(self, voucher: Voucher, action: str) -> None:
        """A manual voucher, or one of APPROVABLE_SOURCES that still stands and falls in an open year."""
        if voucher.source_type not in APPROVABLE_SOURCES:
            return self._assert_manual(voucher, action)
        # locked: cancelling the receipt it came from must not cross with this decision
        self.db.query(Voucher.id).filter(Voucher.id == voucher.id).with_for_update().first()
        self.db.refresh(voucher)
        if voucher.is_cancelled:
            raise HTTPException(409, "Voucher is already cancelled")
        if action == "approve":
            self.assert_open(voucher.society_id, voucher.voucher_date)

    def _manual_lines(self, society_id: UUID, vtype: str, entries: List[dict]) -> List[Line]:
        """The lines of a Receipt, Payment, Journal or Contra, checked
        against the rules of its type."""
        chart = self.ensure_chart(society_id)
        members_dues, creditors = chart["members_dues"], chart["sundry_creditors"]

        lines = []
        for e in entries:
            account = self.get_account(e["account_id"])
            if account.society_id != society_id or not account.is_active:
                raise HTTPException(422, "Ledger not found in this society")
            if account.id == members_dues.id:
                if not e.get("flat_id"):
                    raise HTTPException(422, f"Choose the flat for the {account.name} line")
                self._flat_in_society(e["flat_id"], society_id)
            elif e.get("flat_id"):
                raise HTTPException(422, f"A flat can only be tagged on {members_dues.name}")
            if account.id == creditors.id and not e.get("vendor_id"):
                # what is owed is kept vendor by vendor: a line on Sundry Creditors names its vendor (a payment that debits
                # it was already required to; Phase 5 extends this to every manual line on the ledger)
                raise HTTPException(422, f"Choose the vendor on the {creditors.name} line — what is owed is kept vendor by vendor")
            if e.get("vendor_id"):
                if account.id != creditors.id:
                    raise HTTPException(422, f"A vendor can only be tagged on {creditors.name}")
                from app.modules.vendor.models.vendor import Vendor
                vendor = self.db.query(Vendor).filter(Vendor.id == e["vendor_id"]).first()
                if not vendor or vendor.society_id != society_id:
                    raise HTTPException(422, "Vendor not found in this society")
            if vtype == "payment" and money(e.get("debit")) and account.id == creditors.id:
                self._assert_not_a_billed_payment(society_id, account, e.get("vendor_id"))
            if vtype == "journal" and account.id == members_dues.id and money(e.get("debit")):
                # What a member owes comes from a maintenance bill and nothing else: a journal typed in by hand cannot
                # raise it, or the flat would owe money no bill asks for (no due date, no interest, no reminder). (A payment
                # voucher that debits it is a refund to the member, and stays allowed.)
                raise HTTPException(422, f"{account.name} can only be raised by a maintenance bill. Raise or correct the "
                                         "bill in Billing (a charge head, or a bill adjustment); the books then follow.")
            if vtype == "receipt" and money(e.get("credit")) and account.id == members_dues.id:
                self._assert_not_a_billed_receipt(society_id, e["flat_id"])
            lines.append(Line(account, money(e.get("debit")), money(e.get("credit")),
                              flat_id=e.get("flat_id"), vendor_id=e.get("vendor_id"), narration=e.get("narration")))

        debits = [l for l in lines if l.debit]
        credits = [l for l in lines if l.credit]
        if vtype == "receipt" and not (all(l.account.is_cash_or_bank for l in debits)
                                       and not any(l.account.is_cash_or_bank for l in credits)):
            raise HTTPException(422, "A receipt debits cash or bank and credits the ledger money came from")
        if vtype == "payment" and not (all(l.account.is_cash_or_bank for l in credits)
                                       and not any(l.account.is_cash_or_bank for l in debits)):
            raise HTTPException(422, "A payment credits cash or bank and debits the ledger money went to")
        if vtype == "contra" and not all(l.account.is_cash_or_bank for l in lines):
            raise HTTPException(422, "A contra moves money between cash and bank ledgers only")
        if vtype == "journal" and any(l.account.is_cash_or_bank for l in lines):
            raise HTTPException(422, "A journal doesn't touch cash or bank — use a receipt, payment or contra")
        # Debiting and crediting the very same account (the same flat or vendor, if tagged) changes nothing: a typo that
        # would only clutter the books. Two different flats or vendors under one control ledger are fine.
        def _who(l):
            return (l.account.id, l.flat_id, l.vendor_id)
        same = {_who(l) for l in debits} & {_who(l) for l in credits}
        if same:
            names = sorted({l.account.name for l in lines if _who(l) in same})
            raise HTTPException(422, f"{', '.join(names)} is on both the debit and the credit side, which changes nothing. "
                                     "Remove it, or use two different ledgers (or two different flats or vendors).")
        return lines

    def _assert_not_a_billed_receipt(self, society_id: UUID, flat_id) -> None:
        """A resident's payment is recorded in Billing (Online Payments), which sets it off against the flat's bills,
        issues the receipt and posts it here. A loose Receipt voucher on Members' Dues would lower what the books say the
        flat owes while its bills stay unpaid — still earning interest and reminders — so it is refused while the flat has
        unpaid bills. With none, it is an advance and may be entered."""
        from app.modules.billing.models.billing import BillStatus, MaintenanceBill
        open_bills = self.db.query(MaintenanceBill).filter(
            MaintenanceBill.society_id == society_id, MaintenanceBill.flat_id == flat_id,
            MaintenanceBill.is_active == True,  # noqa: E712
            MaintenanceBill.bill_status.in_((BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE)),
            MaintenanceBill.outstanding > 0).all()
        owed = sum((money(b.outstanding) for b in open_bills), ZERO)
        if owed > 0:
            from app.modules.billing.services.bill_pdf import flat_label
            flat = self._flat_in_society(flat_id, society_id)
            raise HTTPException(422, f"{flat_label(flat)} has unpaid bills ({inr(owed)}). Record the payment in Online "
                                     f"Payments so the bills are marked paid and the resident gets a receipt — a Receipt "
                                     f"voucher on Members' Dues is only for an advance from a flat with nothing unpaid")

    def _assert_not_a_billed_payment(self, society_id: UUID, creditors: Account, vendor_id) -> None:
        """A payment voucher that debits Sundry Creditors is an advance to a vendor. Paying a bill that way would
        reduce what the books owe the vendor without marking the bill paid, so the payables would never agree
        with the ledger (and the bill could be paid twice): bills are paid from the vendor's bills."""
        if not vendor_id:
            raise HTTPException(422, f"Choose the vendor on the {creditors.name} line — what is owed is kept "
                                     f"vendor by vendor")
        from app.modules.vendor.models.vendor import Vendor, VendorInvoice
        rows = self.db.query(VendorInvoice).filter(
            VendorInvoice.society_id == society_id, VendorInvoice.vendor_id == vendor_id,
            VendorInvoice.is_active == True, VendorInvoice.is_paid == False).all()  # noqa: E712
        owed = sum((max(money(i.total_amount) - money(i.tds_amount) - money(i.paid_amount), ZERO) for i in rows), ZERO)
        if owed > 0:
            name = self.db.query(Vendor.company_name).filter(Vendor.id == vendor_id).scalar() or "This vendor"
            raise HTTPException(422, f"{name} has bills still to be paid ({inr(owed)}). Pay them from the vendor's "
                                     f"bills so each bill is marked paid — a payment voucher on {creditors.name} "
                                     f"is only for an advance to a vendor with nothing outstanding")

    @staticmethod
    def snapshot(voucher: Voucher) -> dict:
        """The voucher as it stands, for its revision history."""
        from app.modules.billing.services.bill_pdf import flat_label
        return {
            "voucher_number": voucher.voucher_number, "voucher_date": voucher.voucher_date.isoformat(),
            "amount": str(money(voucher.amount)), "narration": voucher.narration, "reference": voucher.reference,
            "vendor_id": str(voucher.vendor_id) if voucher.vendor_id else None,
            "vendor_name": voucher.vendor.company_name if voucher.vendor else None,
            "entries": [{
                "account_id": str(e.account_id), "account_name": e.account.name if e.account else None,
                "debit": str(money(e.debit)), "credit": str(money(e.credit)),
                "flat_id": str(e.flat_id) if e.flat_id else None,
                "flat_label": flat_label(e.flat) if e.flat else None,
                "vendor_id": str(e.vendor_id) if e.vendor_id else None,
                "vendor_name": e.vendor.company_name if e.vendor else None,
                "narration": e.narration,
            } for e in voucher.entries],
        }

    @staticmethod
    def _assert_manual(voucher: Voucher, action: str) -> None:
        """Only a live voucher the society entered can be corrected or
        cancelled; the app's own postings follow their bill or payment."""
        if voucher.is_cancelled:
            raise HTTPException(409, "Voucher is already cancelled")
        if voucher.source_type:
            raise HTTPException(409, f"This voucher was posted from a bill or payment — {action} that instead")
        if voucher.voucher_type == "closing":
            raise HTTPException(409, "A year-end closing voucher is undone by reopening the year")
        if voucher.reversal_of_id:
            raise HTTPException(409, "A reversal entry can't be changed or cancelled")

    def update_manual_voucher(self, voucher_id: UUID, data: dict, user: User, request=None) -> Voucher:
        """Correct a voucher the society entered: its date, narration,
        reference and lines (the type stays). Both the old and the new date
        must be in an open year. The voucher keeps its number unless it moves
        to another financial year; the version before the edit is kept."""
        voucher = self.get_voucher(voucher_id)
        self._assert_manual(voucher, "edit")
        entry_edit = self.is_entry_only(user)
        if entry_edit:
            self.assert_entry_may_change(voucher, user)
        society_id, new_date = voucher.society_id, data["voucher_date"]
        check_voucher_date(new_date, society_today(self.db, society_id))
        self.assert_open(society_id, voucher.voucher_date)
        self.assert_open(society_id, new_date)
        lines, total = self._balanced(society_id, self._manual_lines(society_id, voucher.voucher_type,
                                                                     data["entries"]))
        if "vendor_id" in data:
            vendor = self.vendor_in_society(data["vendor_id"], society_id)
            if vendor and voucher.voucher_type != "payment":
                raise HTTPException(422, "Only a payment can be made to a vendor")
        before = self.snapshot(voucher)
        voucher.revisions.append(VoucherRevision(
            revision_no=len(voucher.revisions) + 1, snapshot=before, reason=data["reason"],
            edited_by=user.id if user else None))
        if fiscal_year(new_date) != voucher.fiscal_year:
            voucher.voucher_number = self._next_number(society_id, voucher.voucher_type, new_date)
            voucher.fiscal_year = fiscal_year(new_date)
        voucher.voucher_date = new_date
        voucher.amount = total
        voucher.narration = data.get("narration")
        voucher.reference = data.get("reference")
        if "vendor_id" in data:
            voucher.vendor_id = data["vendor_id"]
        voucher.entries.clear()
        self.db.flush()
        self._set_entries(voucher, lines)
        voucher.edited_at = datetime.utcnow()
        voucher.edited_by = user.id if user else None
        if voucher.voucher_type in ("payment", "journal") or entry_edit or voucher.approval_status == "rejected":
            voucher.approval_status = "pending"
            voucher.submitted_at = datetime.utcnow()
            voucher.submitted_by = user.id if user else None
            voucher.approved_at = None
            voucher.approved_by = None
            voucher.approval_note = ("Edited entry resubmitted: waiting for the Committee Treasurer to approve"
                                     if entry_edit or self.entered_by_accounts_entry(voucher)
                                     else "Edited voucher resubmitted for committee/admin approval")
        self._audit(AuditAction.UPDATE, voucher, user, request,
                    old_values={"number": before["voucher_number"], "date": before["voucher_date"],
                                "amount": before["amount"]},
                    new_values={"number": voucher.voucher_number, "date": new_date.isoformat(),
                                "amount": str(total), "reason": data["reason"]})
        self.db.commit()
        self.db.expire_all()
        return self.get_voucher(voucher.id)

    @staticmethod
    def _voucher_loads():
        return (selectinload(Voucher.entries).joinedload(VoucherEntry.account),
                selectinload(Voucher.entries).joinedload(VoucherEntry.flat).joinedload(Flat.wing),
                selectinload(Voucher.entries).joinedload(VoucherEntry.vendor),
                selectinload(Voucher.revisions).joinedload(VoucherRevision.editor),
                joinedload(Voucher.creator), joinedload(Voucher.editor), joinedload(Voucher.vendor))

    def get_voucher(self, voucher_id: UUID) -> Voucher:
        v = self.db.query(Voucher).options(*self._voucher_loads()).filter(Voucher.id == voucher_id).first()
        if not v:
            raise HTTPException(404, "Voucher not found")
        return v

    def cancel(self, voucher: Voucher, reason: str, user: Optional[User]) -> Voucher:
        voucher.is_cancelled = True
        voucher.cancelled_at = datetime.utcnow()
        voucher.cancelled_by = user.id if user else None
        voucher.cancel_reason = reason
        self._release_statement_rows(voucher)
        return voucher

    def _release_statement_rows(self, voucher: Voucher) -> None:
        """A bank statement row matched to a line of a voucher that no longer stands is free to be matched again; so are
        the other lines that row cleared together with it."""
        from app.modules.billing.models.billing import BankStatementEntry, BankStatementMatchStatus
        ids = [e.id for e in voucher.entries]
        if not ids:
            return
        rows = list(self.db.query(BankStatementEntry).filter(BankStatementEntry.matched_entry_id.in_(ids)))
        group_ids = {e.matched_row_id for e in voucher.entries if e.matched_row_id}
        if group_ids:
            rows += list(self.db.query(BankStatementEntry).filter(BankStatementEntry.id.in_(group_ids)))
            for e in self.db.query(VoucherEntry).filter(VoucherEntry.matched_row_id.in_(group_ids)):
                e.cleared_date = e.cleared_by = e.matched_row_id = None
        for row in rows:
            row.match_status, row.matched_entry_id = BankStatementMatchStatus.UNMATCHED, None
            row.matched_by = row.matched_at = None

    def reverse(self, voucher: Voucher, reason: str, user: Optional[User]) -> Voucher:
        """Undo a voucher of a closed year by posting its mirror image in
        the open year; the original stays in that year's books."""
        lines = [Line(e.account, debit=money(e.credit), credit=money(e.debit), flat_id=e.flat_id,
                      vendor_id=e.vendor_id, narration=e.narration) for e in voucher.entries]
        reversal = self.build_voucher(
            voucher.society_id, "journal", self.open_posting_date(voucher.society_id, society_today(self.db, voucher.society_id)), lines,
            narration=f"Reversal of {voucher.voucher_number} (FY {voucher.fiscal_year}, books closed): {reason}",
            reference=voucher.voucher_number, reversal_of_id=voucher.id, user=user)
        voucher.reversed_at = datetime.utcnow()
        self._release_statement_rows(voucher)      # it no longer stands, as when cancelled
        return reversal

    def void(self, voucher: Voucher, reason: str, user: Optional[User]) -> None:
        """Cancel a voucher, or reverse it if its year's books are closed."""
        if self.is_closed(voucher.society_id, voucher.voucher_date):
            self.reverse(voucher, reason, user)
        else:
            self.cancel(voucher, reason, user)

    def cancel_manual_voucher(self, voucher_id: UUID, reason: str, user: User, request=None) -> Voucher:
        voucher = self.get_voucher(voucher_id)
        self._assert_manual(voucher, "cancel")
        self.assert_open(voucher.society_id, voucher.voucher_date)
        self.cancel(voucher, reason, user)
        self._audit(AuditAction.UPDATE, voucher, user, request,
                    new_values={"cancelled": True, "reason": reason, "number": voucher.voucher_number})
        self.db.commit()
        self.db.refresh(voucher)
        return voucher

    def list_vouchers(self, society_id: UUID, voucher_type: Optional[str] = None,
                      date_from: Optional[date] = None, date_to: Optional[date] = None,
                      include_cancelled: bool = True, skip: int = 0, limit: int = 100,
                      vendor_id: Optional[UUID] = None, scope: Optional[str] = None) -> List[Voucher]:
        q = self.db.query(Voucher).options(*self._voucher_loads()).filter(Voucher.society_id == society_id)
        q = self.scope_filter(q, scope)
        if vendor_id:
            q = q.filter(Voucher.vendor_id == vendor_id)
        if voucher_type:
            q = q.filter(Voucher.voucher_type == voucher_type)
        if date_from:
            q = q.filter(Voucher.voucher_date >= date_from)
        if date_to:
            q = q.filter(Voucher.voucher_date <= date_to)
        if not include_cancelled:
            q = q.filter(Voucher.is_cancelled == False)
        return (q.order_by(Voucher.voucher_date.desc(), Voucher.created_at.desc())
                .offset(skip).limit(limit).all())

    # ── Members' vouchers and the society's own ───────────────────────────────

    @staticmethod
    def member_voucher_clause():
        """SQL for "a voucher about the members": one the app posts for a flat (its bill, what it paid, an advance, a
        deposit) or any voucher with a line against a flat, such as a receipt an accountant enters for a member."""
        # an alias, so the same clause works inside a query that is itself over voucher entries
        line = aliased(VoucherEntry)
        has_flat_line = exists().where(line.voucher_id == Voucher.id, line.flat_id.isnot(None))
        # coalesce: a voucher entered by hand has no source, and "NULL IN (...)" is neither true nor false in SQL, which
        # would drop it from the members' list and (negated) from the society's own too.
        return or_(func.coalesce(Voucher.source_type, "").in_(MEMBER_VOUCHER_SOURCES), has_flat_line)

    @classmethod
    def scope_filter(cls, q, scope: Optional[str]):
        """Keep only the residents' vouchers (`members`) or only the society's own (`society`); None keeps all. The query
        must already be over `Voucher`."""
        if scope == "members":
            return q.filter(cls.member_voucher_clause())
        if scope == "society":
            return q.filter(not_(cls.member_voucher_clause()))
        return q

    # ── Balances & statements ─────────────────────────────────────────────────

    def _movements(self, society_id: UUID, *, before: Optional[date] = None, upto: Optional[date] = None,
                   group_by=VoucherEntry.account_id, scope: Optional[str] = None, **filters):
        q = (self.db.query(group_by, func.coalesce(func.sum(VoucherEntry.debit), 0),
                           func.coalesce(func.sum(VoucherEntry.credit), 0))
             .join(Voucher, Voucher.id == VoucherEntry.voucher_id)
             .filter(Voucher.society_id == society_id, Voucher.is_cancelled == False, Voucher.approval_status == "approved"))
        q = self.scope_filter(q, scope)
        if before:
            q = q.filter(Voucher.voucher_date < before)
        if upto:
            q = q.filter(Voucher.voucher_date <= upto)
        for column, value in filters.items():
            q = q.filter(getattr(VoucherEntry, column) == value)
        return {key: money(dr) - money(cr) for key, dr, cr in q.group_by(group_by).all()}

    def balances(self, society_id: UUID, as_of: Optional[date] = None) -> Dict[UUID, Decimal]:
        """{account_id: signed balance} including opening balances."""
        moves = self._movements(society_id, upto=as_of)
        return {a.id: signed_opening(a) + moves.get(a.id, ZERO) for a in self.list_accounts(society_id, True)}

    def chart(self, society_id: UUID, as_of: Optional[date] = None) -> List[dict]:
        balances = self.balances(society_id, as_of)
        accounts = self.list_accounts(society_id)
        out = []
        for g in self.list_groups(society_id):
            rows = [a for a in accounts if a.group_id == g.id]
            total = sum((balances.get(a.id, ZERO) for a in rows), ZERO)
            out.append({"group": g, "accounts": [(a, balances.get(a.id, ZERO)) for a in rows], "total": total})
        return out

    def ledger_statement(self, account_id: UUID, date_from: Optional[date] = None,
                         date_to: Optional[date] = None, flat_id: Optional[UUID] = None,
                         vendor_id: Optional[UUID] = None, scope: Optional[str] = None) -> dict:
        """Opening balance, each posting in the period with the ledgers on
        the other side of it and the running balance, and the closing
        balance. With `flat_id` (Members' Dues) or `vendor_id` (Sundry
        Creditors): that member's or vendor's own account. With `scope` (members or society) only that kind of voucher
        is counted, so the account's own opening balance is left out: the book is that scope's movement alone."""
        account = self.get_account(account_id)
        filters = {"account_id": account.id}
        if flat_id:
            filters["flat_id"] = flat_id
        if vendor_id:
            filters["vendor_id"] = vendor_id
        opening = ZERO if (flat_id or vendor_id or scope) else signed_opening(account)
        if date_from:
            opening += self._movements(account.society_id, before=date_from, group_by=VoucherEntry.account_id,
                                       scope=scope, **filters).get(account.id, ZERO)

        # Only approved vouchers count (the opening balance above and every report use the same rule), so a
        # payment still waiting for approval is not in the account yet.
        q = (self.db.query(VoucherEntry, Voucher)
             .join(Voucher, Voucher.id == VoucherEntry.voucher_id)
             .options(selectinload(Voucher.entries).joinedload(VoucherEntry.account),
                      joinedload(Voucher.creator), joinedload(Voucher.approver))
             .filter(Voucher.society_id == account.society_id, Voucher.is_cancelled == False,
                     Voucher.approval_status == "approved"))
        q = self.scope_filter(q, scope)
        for column, value in filters.items():
            q = q.filter(getattr(VoucherEntry, column) == value)
        if date_from:
            q = q.filter(Voucher.voucher_date >= date_from)
        if date_to:
            q = q.filter(Voucher.voucher_date <= date_to)
        rows = q.order_by(Voucher.voucher_date, Voucher.created_at, VoucherEntry.line_no).all()

        running, lines = opening, []
        total_dr = total_cr = ZERO
        for entry, voucher in rows:
            running += money(entry.debit) - money(entry.credit)
            total_dr += money(entry.debit)
            total_cr += money(entry.credit)
            others = [e.account.name for e in voucher.entries if e.account_id != account.id]
            lines.append({
                "voucher_id": voucher.id, "voucher_number": voucher.voucher_number,
                "voucher_type": voucher.voucher_type, "date": voucher.voucher_date,
                "particulars": ", ".join(dict.fromkeys(others)) or account.name,
                "narration": entry.narration or voucher.narration,
                "debit": money(entry.debit), "credit": money(entry.credit), "balance": running,
                "reference": voucher.reference,
                "entered_by": voucher.creator.full_name if voucher.creator else None,
                "approved_by": voucher.approver.full_name if voucher.approver else None,
                "is_auto": voucher.source_type is not None,
                # the day the bank cleared this line (bank reconciliation); None while it is not cleared
                "cleared_date": entry.cleared_date,
            })
        return {"account": account, "opening": opening, "lines": lines,
                "total_debit": total_dr, "total_credit": total_cr, "closing": running}

    def member_balances(self, society_id: UUID, as_of: Optional[date] = None) -> List[dict]:
        """Each flat's account with the society. `dues`: what its bills still leave to pay (Members' Dues, Dr);
        `advance`: maintenance paid ahead — the Advance Maintenance ledger plus any credit left on Members' Dues;
        `balance`: dues less advance (Dr: the member owes the society, Cr: paid in advance)."""
        dues = self.system_account(society_id, "members_dues")
        advance_ledger = self.system_account(society_id, "advance_maintenance")
        moves = self._movements(society_id, upto=as_of, group_by=VoucherEntry.flat_id, account_id=dues.id)
        held = self._movements(society_id, upto=as_of, group_by=VoucherEntry.flat_id, account_id=advance_ledger.id)
        flats = (self.db.query(Flat).join(Wing, Wing.id == Flat.wing_id)
                 .filter(Wing.society_id == society_id, Flat.is_active == True)
                 .options(joinedload(Flat.wing), selectinload(Flat.residents)).all())
        rows = []
        for f in flats:
            owed = moves.get(f.id, ZERO)
            ahead = -held.get(f.id, ZERO) + max(-owed, ZERO)         # Cr on the advance ledger is a positive advance
            owed = max(owed, ZERO)
            rows.append({"flat": f, "dues": owed, "advance": ahead, "balance": owed - ahead})
        rows.sort(key=lambda r: ((r["flat"].wing.name if r["flat"].wing else ""), r["flat"].flat_number))
        return rows

    def summary(self, society_id: UUID) -> dict:
        balances = self.balances(society_id)
        accounts = self.list_accounts(society_id)
        chart = self.ensure_chart(society_id)
        today = society_today(self.db, society_id)
        fy_from = fiscal_year_start(today)
        year = (self.db.query(Account.id, AccountGroup.nature,
                              func.coalesce(func.sum(VoucherEntry.debit), 0),
                              func.coalesce(func.sum(VoucherEntry.credit), 0))
                .join(VoucherEntry, VoucherEntry.account_id == Account.id)
                .join(Voucher, Voucher.id == VoucherEntry.voucher_id)
                .join(AccountGroup, AccountGroup.id == Account.group_id)
                .filter(Voucher.society_id == society_id, Voucher.is_cancelled == False,
                        Voucher.approval_status == "approved", Voucher.voucher_date >= fy_from,
                        AccountGroup.nature.in_(("income", "expense")))
                .group_by(Account.id, AccountGroup.nature).all())
        income = sum((money(cr) - money(dr) for _, n, dr, cr in year if n == "income"), ZERO)
        expense = sum((money(dr) - money(cr) for _, n, dr, cr in year if n == "expense"), ZERO)
        return {
            "cash": sum((balances.get(a.id, ZERO) for a in accounts if a.is_cash), ZERO),
            "bank": sum((balances.get(a.id, ZERO) for a in accounts if a.is_bank), ZERO),
            "members_dues": balances.get(chart["members_dues"].id, ZERO),
            "creditors": -balances.get(chart["sundry_creditors"].id, ZERO),
            "fy": fiscal_year(today), "fy_income": income, "fy_expense": expense,
            "cash_bank_accounts": [(a, balances.get(a.id, ZERO)) for a in accounts if a.is_cash_or_bank],
            "warnings": self.book_warnings(accounts, balances),
        }

    def book_warnings(self, accounts: List[Account], balances: Dict[UUID, Decimal]) -> List[dict]:
        """Things in the books that are almost certainly a mistake, shown on the Accounts page the way Tally
        flags a negative cash balance: cash or a bank ledger in credit (more paid out than ever came in, so an
        opening balance or a receipt is missing), and opening balances that don't agree."""
        out: List[dict] = []
        for a in accounts:
            bal = balances.get(a.id, ZERO)
            if a.is_cash_or_bank and bal < 0:
                out.append({
                    "code": "negative_cash" if a.is_cash else "negative_bank", "account_id": a.id,
                    "message": f"{a.name} is {inr(-bal)} in credit (negative). More has been paid out than was "
                               f"ever received — enter its opening balance or the missing receipt.",
                })
        opening = sum((signed_opening(a) for a in accounts), ZERO)
        if opening:
            out.append({
                "code": "opening_unbalanced", "account_id": None,
                "message": f"Opening balances don't agree — debits and credits differ by {inr(abs(opening))}. "
                           f"Check the opening balance of each ledger in the Chart of Accounts.",
            })
        return out
