from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.society import Society
from app.models.user import User
from app.modules.accounts.models.accounts import Account
from app.modules.accounts.services.accounts_service import fiscal_year, fiscal_year_bounds
from app.modules.accounts.services.postings import AccountPostings
from app.modules.fd_register.models.fd import PAYOUT_LABELS, STATUS_LABELS, FdInterest, FixedDeposit
from app.modules.fd_register.schemas.fd import (
    CloseIn, FdIn, FdOut, FyOut, FyRow, InterestIn, InterestOut, LadderBucket, LadderOut, RegisterOut, RegisterTotals, RenewIn,
)
from app.modules.fd_register.services import calculator as calc
from app.services.audit_service import AuditService

ZERO = Decimal("0.00")
LADDER = [("overdue", "Past maturity, not yet closed", None, -1), ("d30", "Within 30 days", 0, 30), ("d60", "31 to 60 days", 31, 60),
          ("d90", "61 to 90 days", 61, 90), ("d180", "91 to 180 days", 91, 180), ("later", "Later", 181, None)]


class FdService:
    def __init__(self, db: Session):
        self.db = db

    def _log(self, action, obj, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="fd_register", entity_id=str(obj.id), entity_type=type(obj).__name__,
                         user=user, request=request, **kw)

    def _fd(self, fd_id: UUID, user: User) -> FixedDeposit:
        fd = self.db.get(FixedDeposit, fd_id)
        if fd is None:
            raise HTTPException(404, "Fixed deposit not found")
        assert_society_access(user, fd.society_id)
        return fd

    def _check_account(self, account_id: Optional[UUID], society_id: UUID) -> None:
        if account_id is None:
            return
        a = self.db.get(Account, account_id)
        if a is None or a.society_id != society_id:
            raise HTTPException(404, "Ledger account not found")

    def _no_duplicate(self, society_id: UUID, bank: str, number: str, except_id: Optional[UUID] = None) -> None:
        q = self.db.query(FixedDeposit).filter(
            FixedDeposit.society_id == society_id, FixedDeposit.bank_name == bank, FixedDeposit.fd_number == number,
            FixedDeposit.status != "cancelled")
        if except_id:
            q = q.filter(FixedDeposit.id != except_id)
        if q.first():
            raise HTTPException(409, f"{bank} FD {number} is already in the register")

    # ── presenting ───────────────────────────────────────────────────────────

    def _out(self, fd: FixedDeposit, as_of: date) -> FdOut:
        accrued = calc.accrued_interest(fd.principal, fd.maturity_value, fd.rate_pct, fd.start_date, fd.maturity_date,
                                        fd.interest_payout, fd.compounding, as_of, stop=fd.closed_on)
        expected = calc.expected_total_interest(fd.principal, fd.maturity_value, fd.rate_pct, fd.start_date, fd.maturity_date,
                                                fd.interest_payout, fd.compounding)
        received = sum((i.amount for i in fd.interest), ZERO)
        tds = sum((i.tds for i in fd.interest), ZERO)
        return FdOut(
            id=fd.id, bank_name=fd.bank_name, branch=fd.branch, fd_number=fd.fd_number, purpose=fd.purpose, account_id=fd.account_id,
            principal=fd.principal, rate_pct=fd.rate_pct, interest_payout=fd.interest_payout, payout_label=PAYOUT_LABELS[fd.interest_payout],
            compounding=fd.compounding, start_date=fd.start_date, maturity_date=fd.maturity_date,
            tenure_days=(fd.maturity_date - fd.start_date).days, maturity_value=fd.maturity_value, maturity_from_bank=fd.maturity_from_bank,
            expected_interest=expected, accrued_interest=accrued, interest_received=received, tds_deducted=tds,
            days_to_maturity=(fd.maturity_date - as_of).days if fd.status == "active" else None, auto_renew=fd.auto_renew,
            lien_note=fd.lien_note, notes=fd.notes, status=fd.status, status_label=STATUS_LABELS[fd.status], closed_on=fd.closed_on,
            amount_received=fd.amount_received, close_reason=fd.close_reason, renewed_from_id=fd.renewed_from_id,
            renewed_to_id=fd.renewed_to_id,
            interest=[InterestOut(id=i.id, received_on=i.received_on, amount=i.amount, tds=i.tds, note=i.note) for i in fd.interest])

    # ── adding and changing ──────────────────────────────────────────────────

    @staticmethod
    def _maturity(data, principal, rate, start, maturity, payout, compounding, given):
        if given is not None:
            return calc.money(given), True
        return calc.maturity_value(principal, rate, start, maturity, payout, compounding), False

    def create(self, data: FdIn, user: User, request=None) -> FdOut:
        society_id = resolve_create_society_id(user, data.society_id)
        self._check_account(data.account_id, society_id)
        self._no_duplicate(society_id, data.bank_name, data.fd_number)
        mv, from_bank = self._maturity(data, data.principal, data.rate_pct, data.start_date, data.maturity_date,
                                       data.interest_payout, data.compounding, data.maturity_value)
        fd = FixedDeposit(
            society_id=society_id, created_by=user.id, account_id=data.account_id, bank_name=data.bank_name, branch=data.branch,
            fd_number=data.fd_number, purpose=data.purpose, principal=data.principal, rate_pct=data.rate_pct,
            interest_payout=data.interest_payout, compounding=data.compounding, start_date=data.start_date,
            maturity_date=data.maturity_date, maturity_value=mv, maturity_from_bank=from_bank, auto_renew=data.auto_renew,
            lien_note=data.lien_note, notes=data.notes, status="active")
        self.db.add(fd)
        self.db.flush()
        self._log(AuditAction.CREATE, fd, user, request, new_values={"bank": fd.bank_name, "fd": fd.fd_number, "principal": str(fd.principal)})
        AccountPostings(self.db).run("post_fd", fd, user)
        self.db.commit()
        return self._out(fd, date.today())

    def update(self, fd_id: UUID, data: FdIn, user: User, request=None) -> FdOut:
        fd = self._fd(fd_id, user)
        if fd.status != "active":
            raise HTTPException(409, f"A {fd.status} deposit cannot be changed")
        self._check_account(data.account_id, fd.society_id)
        self._no_duplicate(fd.society_id, data.bank_name, data.fd_number, fd.id)
        mv, from_bank = self._maturity(data, data.principal, data.rate_pct, data.start_date, data.maturity_date,
                                       data.interest_payout, data.compounding, data.maturity_value)
        for k in ("account_id", "bank_name", "branch", "fd_number", "purpose", "principal", "rate_pct", "interest_payout",
                  "compounding", "start_date", "maturity_date", "auto_renew", "lien_note", "notes"):
            setattr(fd, k, getattr(data, k))
        fd.maturity_value, fd.maturity_from_bank = mv, from_bank
        self._log(AuditAction.UPDATE, fd, user, request, new_values={"fd": fd.fd_number, "principal": str(fd.principal)})
        AccountPostings(self.db).run("post_fd", fd, user)
        self.db.commit()
        return self._out(fd, date.today())

    def cancel(self, fd_id: UUID, reason: str, user: User, request=None) -> FdOut:
        """An entry made in error. A deposit that has had interest recorded must be closed instead."""
        fd = self._fd(fd_id, user)
        if fd.status != "active":
            raise HTTPException(409, f"A {fd.status} deposit cannot be cancelled")
        if fd.interest:
            raise HTTPException(409, "Interest has been recorded on this deposit: close it instead")
        fd.status, fd.close_reason, fd.closed_on = "cancelled", reason, date.today()
        self._log(AuditAction.UPDATE, fd, user, request, new_values={"cancelled": reason})
        AccountPostings(self.db).run("cancel_fd", fd, reason, user)
        self.db.commit()
        return self._out(fd, date.today())

    # ── interest and closing ─────────────────────────────────────────────────

    def add_interest(self, fd_id: UUID, data: InterestIn, user: User, request=None) -> FdOut:
        fd = self._fd(fd_id, user)
        if fd.status != "active":
            raise HTTPException(409, f"A {fd.status} deposit cannot take more interest")
        if data.received_on < fd.start_date or data.received_on > date.today():
            raise HTTPException(422, "The interest cannot be received before the deposit started or in the future")
        row = FdInterest(received_on=data.received_on, amount=data.amount, tds=data.tds, note=data.note)
        fd.interest.append(row)
        self.db.flush()
        self._log(AuditAction.UPDATE, fd, user, request, new_values={"interest": str(data.amount), "tds": str(data.tds)})
        AccountPostings(self.db).run("post_fd_interest", fd, row, user)
        self.db.commit()
        return self._out(fd, date.today())

    def remove_interest(self, fd_id: UUID, interest_id: UUID, user: User, request=None) -> FdOut:
        fd = self._fd(fd_id, user)
        row = next((i for i in fd.interest if i.id == interest_id), None)
        if row is None:
            raise HTTPException(404, "Interest entry not found")
        if fd.status != "active":
            raise HTTPException(409, f"A {fd.status} deposit cannot be changed")
        AccountPostings(self.db).run("cancel_fd_interest", fd, row, user)
        fd.interest.remove(row)
        self.db.flush()
        self._log(AuditAction.UPDATE, fd, user, request, new_values={"interest_removed": str(row.amount)})
        self.db.commit()
        return self._out(fd, date.today())

    def _close(self, fd: FixedDeposit, data: CloseIn, status_if_mature: str) -> str:
        if fd.status != "active":
            raise HTTPException(409, f"This deposit is already {fd.status}")
        if data.closed_on < fd.start_date or data.closed_on > date.today():
            raise HTTPException(422, "The closing date cannot be before the deposit started or in the future")
        if data.interest > data.amount_received:
            raise HTTPException(422, "The interest cannot be more than the amount the bank paid")
        if data.tds > data.interest:
            raise HTTPException(422, "The tax deducted cannot be more than the interest")
        status = status_if_mature if data.closed_on >= fd.maturity_date else "closed"
        if status == "closed" and not data.reason:
            raise HTTPException(422, "Give the reason for closing before the maturity date")
        fd.status, fd.closed_on, fd.amount_received, fd.close_reason = status, data.closed_on, data.amount_received, data.reason
        if data.interest > 0:
            fd.interest.append(FdInterest(received_on=data.closed_on, amount=data.interest, tds=data.tds, note="On closing"))
        self.db.flush()
        return status

    def close(self, fd_id: UUID, data: CloseIn, user: User, request=None) -> FdOut:
        fd = self._fd(fd_id, user)
        status = self._close(fd, data, "matured")
        self._log(AuditAction.UPDATE, fd, user, request, new_values={"closed": status, "received": str(data.amount_received)})
        AccountPostings(self.db).run("post_fd_close", fd, data.tds, user)
        self.db.commit()
        return self._out(fd, date.today())

    def renew(self, fd_id: UUID, data: RenewIn, user: User, request=None) -> FdOut:
        """Close this deposit into a new one. Returns the new deposit."""
        old = self._fd(fd_id, user)
        start = data.new_start_date or data.closed_on
        if data.new_maturity_date <= start:
            raise HTTPException(422, "The new maturity date must be after the new start date")
        self._no_duplicate(old.society_id, old.bank_name, data.new_fd_number)
        self._close(old, data, "renewed")
        if old.status == "closed":                   # renewed before maturity is still a renewal
            old.status = "renewed"
        mv, from_bank = self._maturity(data, data.new_principal, data.new_rate_pct, start, data.new_maturity_date,
                                       data.new_interest_payout, data.new_compounding, data.new_maturity_value)
        new = FixedDeposit(
            society_id=old.society_id, created_by=user.id, account_id=old.account_id, bank_name=old.bank_name, branch=old.branch,
            fd_number=data.new_fd_number, purpose=old.purpose, principal=data.new_principal, rate_pct=data.new_rate_pct,
            interest_payout=data.new_interest_payout, compounding=data.new_compounding, start_date=start,
            maturity_date=data.new_maturity_date, maturity_value=mv, maturity_from_bank=from_bank, auto_renew=old.auto_renew,
            lien_note=old.lien_note, status="active", renewed_from_id=old.id)
        self.db.add(new)
        self.db.flush()
        old.renewed_to_id = new.id
        AccountPostings(self.db).run("post_fd_close", old, data.tds, user)
        AccountPostings(self.db).run("post_fd", new, user)
        self._log(AuditAction.CREATE, new, user, request, new_values={"renewed_from": old.fd_number, "fd": new.fd_number,
                                                                     "principal": str(new.principal)})
        self.db.commit()
        return self._out(new, date.today())

    # ── reading ──────────────────────────────────────────────────────────────

    def get(self, fd_id: UUID, user: User) -> FdOut:
        return self._out(self._fd(fd_id, user), date.today())

    def _rows(self, society_id: UUID, status: Optional[str], bank: Optional[str]) -> List[FixedDeposit]:
        q = self.db.query(FixedDeposit).filter(FixedDeposit.society_id == society_id, FixedDeposit.status != "cancelled")
        if status == "open":
            q = q.filter(FixedDeposit.status == "active")
        elif status:
            q = q.filter(FixedDeposit.status == status)
        if bank:
            q = q.filter(FixedDeposit.bank_name == bank)
        return q.order_by(FixedDeposit.maturity_date, FixedDeposit.bank_name).all()

    def register(self, society_id: UUID, user: User, status: Optional[str] = "open", bank: Optional[str] = None,
                 as_of: Optional[date] = None) -> RegisterOut:
        assert_society_access(user, society_id)
        as_of = as_of or date.today()
        rows = [self._out(fd, as_of) for fd in self._rows(society_id, status, bank)]
        by_bank, by_purpose = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
        for r in rows:
            if r.status == "active":
                by_bank[r.bank_name] += r.principal
                by_purpose[r.purpose or "Not stated"] += r.principal
        live = [r for r in rows if r.status == "active"]
        totals = RegisterTotals(
            count=len(live), principal=sum((r.principal for r in live), ZERO),
            accrued_interest=sum((r.accrued_interest for r in live), ZERO),
            maturity_value=sum((r.maturity_value for r in live), ZERO), by_bank=dict(by_bank), by_purpose=dict(by_purpose))
        return RegisterOut(as_of=as_of, totals=totals, rows=rows)

    def ladder(self, society_id: UUID, user: User, as_of: Optional[date] = None) -> LadderOut:
        """The deposits still held, grouped by how soon they mature."""
        assert_society_access(user, society_id)
        as_of = as_of or date.today()
        live = [self._out(fd, as_of) for fd in self._rows(society_id, "open", None)]
        buckets = []
        for key, label, lo, hi in LADDER:
            if key == "overdue":
                inside = [f for f in live if f.days_to_maturity < 0]
            else:
                inside = [f for f in live if f.days_to_maturity >= lo and (hi is None or f.days_to_maturity <= hi)]
            buckets.append(LadderBucket(key=key, label=label, count=len(inside), principal=sum((f.principal for f in inside), ZERO),
                                        maturity_value=sum((f.maturity_value for f in inside), ZERO), fds=inside))
        return LadderOut(as_of=as_of, buckets=buckets)

    def fy_statement(self, society_id: UUID, user: User, fy: Optional[str] = None) -> FyOut:
        """Interest earned in a financial year (for the accounts), interest actually received and the tax deducted."""
        assert_society_access(user, society_id)
        fy = fy or fiscal_year(date.today())
        start, end = fiscal_year_bounds(fy)
        rows, a, r, t = [], ZERO, ZERO, ZERO
        for fd in self.db.query(FixedDeposit).filter(FixedDeposit.society_id == society_id, FixedDeposit.status != "cancelled",
                                                     FixedDeposit.start_date <= end).order_by(FixedDeposit.bank_name, FixedDeposit.fd_number).all():
            accrued = calc.accrued_between(fd.principal, fd.maturity_value, fd.rate_pct, fd.start_date, fd.maturity_date,
                                           fd.interest_payout, fd.compounding, start, end + timedelta(days=1), stop=fd.closed_on)
            got = [i for i in fd.interest if start <= i.received_on <= end]
            received, tds = sum((i.amount for i in got), ZERO), sum((i.tds for i in got), ZERO)
            if accrued == 0 and received == 0:
                continue
            rows.append(FyRow(fd_id=fd.id, bank_name=fd.bank_name, fd_number=fd.fd_number, principal=fd.principal, accrued=accrued,
                              received=received, tds=tds, not_yet_received=accrued - received))
            a, r, t = a + accrued, r + received, t + tds
        return FyOut(fy=fy, rows=rows, accrued=a, received=r, tds=t)

    def pdf(self, society_id: UUID, user: User, status: Optional[str], as_of: Optional[date]):
        from app.modules.fd_register.services.fd_pdf import generate_register_pdf
        reg = self.register(society_id, user, status, None, as_of)
        return generate_register_pdf(reg, self.db.get(Society, society_id))
