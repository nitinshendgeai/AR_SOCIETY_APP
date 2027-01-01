"""Which ledger a charge is credited to, decided when the bill is made.

A fund contribution is held for the members, so it is credited to a ledger under "Reserve Fund & Other Funds"; a
charge the society earns or recovers is credited to an income ledger. The ledger chosen here is kept on the bill line
(InvoiceLineItem.credit_ledger_id) and the posting follows it, so later changes to a mapping do not move a bill that
is already made.

A fund that has no valid ledger is reported as a problem, which stops the bills: posting itself never fails a billing
action (see AccountPostings.run), so it is too late to refuse there."""
from typing import Optional, Tuple
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.modules.accounts.models.accounts import Account
from app.modules.accounts.services.accounts_service import AccountsService
from app.modules.accounts.services.chart_of_accounts import (
    CHARGE_TYPE_LEDGER, ELEMENT_LEDGER, bill_line_ledger_key,
)
from app.modules.billing.models.billing import (
    BillStatus, ChargeType, FlatCharge, FlatChargeKind, FlatChargeStatus, MaintenanceBill, MaintenanceChargeConfig, MaintenanceElement,
)

FUND_GROUP = "funds"
FUND = "fund"
INCOME = "income"

FUND_CODES = {"sinking_fund", "repair_fund", "reserve_fund", "contingency_fund", "education_fund", "major_repair_fund",
              "building_fund"}
FUND_CHARGE_TYPES = {ChargeType.SINKING_FUND, ChargeType.REPAIR_FUND}
# Types that say nothing about whether the money is a fund or income, so someone has to.
UNSAID_CHARGE_TYPES = {ChargeType.OTHER, ChargeType.SPECIAL_ASSESSMENT}


def _reads_like_fund(name: Optional[str]) -> bool:
    return "fund" in (name or "").lower()


def ledger_kind(account: Optional[Account]) -> Optional[str]:
    """'fund', 'income', or None for a ledger no charge may be credited to."""
    group = account.group if account is not None else None
    if group is None:
        return None
    if group.system_key == FUND_GROUP:
        return FUND
    return INCOME if group.nature == INCOME else None


# The shifting ledgers take only shifting receipts, so no bill may credit them.
SHIFTING_LEDGER_KEYS = ("shifting_inward", "shifting_outward")


def _usable(account: Optional[Account], society_id: UUID) -> bool:
    return (account is not None and account.society_id == society_id and account.is_active
            and ledger_kind(account) is not None)


def check_ledger(db: Session, society_id: UUID, ledger_id: UUID) -> Account:
    """The ledger a person chose for a charge, or 422."""
    account = db.get(Account, ledger_id)
    if account is None or account.society_id != society_id:
        raise HTTPException(422, "That ledger is not in this society's chart of accounts")
    if not account.is_active:
        raise HTTPException(422, f"The ledger '{account.name}' is closed")
    if account.system_key in SHIFTING_LEDGER_KEYS:
        raise HTTPException(422, f"'{account.name}' takes only shifting receipts. A shifting charge is raised as a "
                                 f"shifting request")
    if ledger_kind(account) is None:
        raise HTTPException(422, f"'{account.name}' is neither a fund nor an income ledger")
    return account


def selectable_ledgers(db: Session, society_id: UUID) -> list:
    AccountsService(db).ensure_chart(society_id)
    rows = db.query(Account).filter(Account.society_id == society_id, Account.is_active == True).all()  # noqa: E712
    out = [{"id": str(a.id), "name": a.name, "code": a.code, "kind": ledger_kind(a)} for a in rows if ledger_kind(a) and a.system_key not in SHIFTING_LEDGER_KEYS]
    return sorted(out, key=lambda r: (r["kind"] != FUND, r["code"] or "9999", r["name"].lower()))


def _standard(db: Session, society_id: UUID, key: Optional[str]) -> Optional[Account]:
    return AccountsService(db).system_account(society_id, key) if key else None


def head_credit(db: Session, society_id: UUID, charge: MaintenanceChargeConfig) -> Tuple[Optional[UUID], Optional[str]]:
    """(ledger to keep on this head's bill lines, or None to follow the standard posting rules; problem that stops the
    bills, or None)."""
    element = db.get(MaintenanceElement, charge.element_id) if charge.element_id else None
    if element is None:
        where = f"Edit the charge head '{charge.name}' and choose 'Credit to'."
        if charge.credit_ledger_id is not None:
            account = db.get(Account, charge.credit_ledger_id)
            if _usable(account, society_id):
                return account.id, None
            return None, f"{charge.name}: the ledger chosen for it is closed or missing. {where}"
        if charge.charge_type in FUND_CHARGE_TYPES:
            account = _standard(db, society_id, CHARGE_TYPE_LEDGER[charge.charge_type])
            if ledger_kind(account) == FUND and account.is_active:
                return account.id, None
            return None, f"{charge.name}: its fund ledger is closed. Reopen it in the Chart of Accounts."
        if charge.charge_type in UNSAID_CHARGE_TYPES or _reads_like_fund(charge.name):
            return None, f"{charge.name}: say whether it is a fund or income. {where}"
        return None, None

    explicit = db.get(Account, element.credit_ledger_id) if element.credit_ledger_id else None
    explicit_ok = _usable(explicit, society_id)
    flag = element.is_fund_contribution
    where = f"Set it on '{element.name}' in Maintenance Elements."

    is_fund = flag
    if flag is None:
        is_fund = (element.code in FUND_CODES or element.category in FUND_CHARGE_TYPES
                   or (explicit_ok and ledger_kind(explicit) == FUND))
        # A name never decides where money goes; it only makes the app ask.
        unsaid = not element.is_system and element.category in UNSAID_CHARGE_TYPES
        if not is_fund and not explicit_ok and (unsaid or _reads_like_fund(element.name) or _reads_like_fund(charge.name)):
            return None, (f"{charge.name}: say whether it is a fund contribution and choose the ledger it is "
                          f"credited to. {where}")

    if not is_fund:
        closed = element.credit_ledger_id is not None and (
            explicit is None or explicit.society_id != society_id or not explicit.is_active)
        if closed:
            return None, f"{charge.name}: the ledger chosen for it is closed or missing. {where}"
        if flag is False and explicit_ok and ledger_kind(explicit) == FUND:
            return None, f"{charge.name}: it is marked as not a fund but is credited to a fund ledger. {where}"
        return (explicit.id if explicit_ok else None), None

    # Only a standard element brings its own fund ledger; one a society made has to have it chosen.
    target = explicit
    if element.credit_ledger_id is None and element.is_system:
        key = ELEMENT_LEDGER.get(element.code) or CHARGE_TYPE_LEDGER.get(element.category)
        target = _standard(db, society_id, key)
    if not _usable(target, society_id) or ledger_kind(target) != FUND:
        return None, f"{charge.name}: it is a fund contribution but has no valid fund ledger. {where}"
    return target.id, None


def flat_charge_credit(db: Session, society_id: UUID, fc: FlatCharge) -> Tuple[Optional[UUID], Optional[str]]:
    """The same for an additional charge on one flat. A fine always goes to Fines & Penalties."""
    if fc.kind == FlatChargeKind.FINE:
        return None, None
    if fc.credit_ledger_id is not None:
        account = db.get(Account, fc.credit_ledger_id)
        if _usable(account, society_id):
            return account.id, None
        return None, f"{fc.title}: the ledger chosen for this charge is closed or missing. Cancel it and add it again."
    if fc.charge_type == ChargeType.SPECIAL_ASSESSMENT:
        return None, (f"{fc.title}: this levy has no ledger yet. Open it under Special Levy, choose what it is for and "
                      f"post it to bills again.")
    if fc.charge_type in FUND_CHARGE_TYPES:
        account = _standard(db, society_id, CHARGE_TYPE_LEDGER[fc.charge_type])
        if _usable(account, society_id) and ledger_kind(account) == FUND:
            return account.id, None
        return None, f"{fc.title}: its fund ledger is closed. Reopen it in the Chart of Accounts."
    if needs_choice(fc):
        return None, (f"{fc.title}: say whether it is a fund or income. Open it under Fines & Charges and choose a "
                      f"ledger.")
    return None, None


def needs_choice(fc: FlatCharge) -> bool:
    """An additional charge a person entered that nothing classifies. Charges another module raises say what they are
    (an amenity booking, a parking fine), and so does the standard fund type."""
    return (fc.kind == FlatChargeKind.EXTRA and fc.credit_ledger_id is None and fc.source_type is None
            and (fc.charge_type is None or fc.charge_type == ChargeType.OTHER))


def still_open_to_choice(fc: FlatCharge) -> bool:
    """Waiting for a bill, or on one that has not been issued and was made without any ledger for it. The second kind
    has to be classified where it is: regenerating the bill releases the charge and needs the answer at once."""
    if fc.status == FlatChargeStatus.ACTIVE:
        return True
    return (fc.status == FlatChargeStatus.BILLED and fc.credit_ledger_id is None
            and fc.bill is not None and fc.bill.bill_status == BillStatus.GENERATED)


def unissued_problems(db: Session, bill: MaintenanceBill) -> list:
    """Why a bill made before lines carried their ledger must not be posted as it stands. Lines made since carry their
    charge head or additional charge and were classified when the bill was made, so only older ones are looked at.
    An older line passes when what billed it needs no choice, or would be credited to the ledger chosen for it now."""
    from app.modules.accounts.services.postings import AccountPostings    # postings imports billing: import late
    posting = AccountPostings(db)
    sid, problems = bill.society_id, []
    # the additional charges that can be behind a line: those on this bill, and recurring ones, which stay unattached
    charges = db.query(FlatCharge).filter(
        FlatCharge.society_id == sid, FlatCharge.flat_id == bill.flat_id,
        or_(FlatCharge.bill_id == bill.id, FlatCharge.recurring == True),                       # noqa: E712
    ).all()

    def posts_to(li) -> Optional[UUID]:
        account = posting._configured_ledger(sid, li) or posting.accounts.system_account(
            sid, bill_line_ledger_key(li, posting._element_code(sid, li.description)))
        return account.id if account is not None else None

    for li in bill.line_items:
        desc = (li.description or "").lower()
        if (li.charge_config_id or li.flat_charge_id or li.credit_ledger_id or li.charge_type == ChargeType.PENALTY
                or "non-occupancy" in desc):
            continue
        head = db.query(MaintenanceChargeConfig).filter(
            MaintenanceChargeConfig.society_id == sid, MaintenanceChargeConfig.name == li.description,
            MaintenanceChargeConfig.charge_type == li.charge_type,
        ).order_by(MaintenanceChargeConfig.is_active.desc()).first()
        found = [head_credit(db, sid, head)] if head is not None else []
        fc = next((c for c in charges
                   if c.title == li.description and (c.charge_type or ChargeType.OTHER) == li.charge_type), None)
        if fc is not None:
            found.append(flat_charge_credit(db, sid, fc))
        if not found:
            if li.charge_type in UNSAID_CHARGE_TYPES or _reads_like_fund(li.description):
                problems.append(li.description)
        elif any(problem or (ledger_id is not None and posts_to(li) != ledger_id) for ledger_id, problem in found):
            problems.append(li.description)
    return problems
