"""Money (or an authorised settlement) that reduces what the developer owes the society.

  Developer pays, flats named        Dr Bank                                   Cr Developer Recoverable (each flat)
  Developer pays, no flat details    Dr Bank                                   Cr Developer Recovery – Unapplied (clearing)
  …allocated later                   Dr Developer Recovery – Unapplied         Cr Developer Recoverable (each flat)
  Authorised settlement / write-off  Dr a chosen ledger (default Miscellaneous Expenses)   Cr Developer Recoverable (each flat)

A bulk payment is never spread over the flats by the program: it waits in the clearing ledger, visible as its own balance,
until a person allocates it. An allocation can neither exceed what is still unapplied nor what the flat's advance still
owes the society. Reversals are mirror vouchers."""
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.accounts.models.accounts import Account, Voucher
from app.modules.accounts.services.accounts_service import Line
from app.modules.developer_advance.models.developer_advance import (
    BOOKED_STATUSES, MV_RECOVERY, MV_RECOVERY_REVERSAL, MV_SETTLEMENT, MV_SETTLEMENT_REVERSAL, Developer,
    DeveloperAdvanceRecord, DeveloperRecovery, DeveloperRecoveryAllocation,
)
from app.modules.developer_advance.services.batches import scoped
from app.modules.developer_advance.services.common import ZERO, audit, flat_label, money, record_event
from app.modules.developer_advance.services.ledger import (
    SRC_RECOVERY, SRC_RECOVERY_ALLOCATION, SRC_SETTLEMENT, AdvanceLedger,
)
from app.utils.local_time import society_today


def allocated_to_advance(db: Session, advance_id: UUID) -> Decimal:
    return money(db.query(func.coalesce(func.sum(DeveloperRecoveryAllocation.amount), 0)).filter(
        DeveloperRecoveryAllocation.advance_id == advance_id, DeveloperRecoveryAllocation.reversed_at.is_(None)).scalar())


def recoverable_outstanding(db: Session, rec: DeveloperAdvanceRecord) -> Decimal:
    """What the developer still owes for this advance: recognised less recoveries and settlements allocated to it."""
    if rec.status not in BOOKED_STATUSES:
        return ZERO
    return money(rec.recognised_amount) - allocated_to_advance(db, rec.id)


def allocated_total(db: Session, recovery_id: UUID) -> Decimal:
    return money(db.query(func.coalesce(func.sum(DeveloperRecoveryAllocation.amount), 0)).filter(
        DeveloperRecoveryAllocation.recovery_id == recovery_id, DeveloperRecoveryAllocation.reversed_at.is_(None)).scalar())


def unapplied_amount(db: Session, recovery: DeveloperRecovery) -> Decimal:
    if recovery.reversed_at is not None or recovery.kind != "recovery":
        return ZERO
    return money(recovery.amount) - allocated_total(db, recovery.id)


class RecoveryService:

    def __init__(self, db: Session):
        self.db = db
        self.ledger = AdvanceLedger(db)

    def get(self, recovery_id: UUID, user: User, lock: bool = False) -> DeveloperRecovery:
        q = self.db.query(DeveloperRecovery).filter(DeveloperRecovery.id == recovery_id)
        if lock:
            q = q.with_for_update().populate_existing()
        rec = q.first()
        if rec is None:
            raise HTTPException(404, "Recovery not found")
        scoped(user, rec.society_id)
        return rec

    def _number(self, society_id: UUID, prefix: str) -> str:
        n = (self.db.query(func.count(DeveloperRecovery.id)).filter(
            DeveloperRecovery.society_id == society_id, DeveloperRecovery.recovery_number.like(f"{prefix}-%")).scalar() or 0) + 1
        while self.db.query(DeveloperRecovery.id).filter(
                DeveloperRecovery.society_id == society_id, DeveloperRecovery.recovery_number == f"{prefix}-{n:04d}").first():
            n += 1
        return f"{prefix}-{n:04d}"

    def _check_allocations(self, society_id: UUID, developer_id: UUID, allocations: List[dict], limit: Optional[Decimal]):
        """The advance records (locked) each allocation names, validated: this society and developer, booked, the amount
        positive and within what the advance still owes, one entry per advance; the total within `limit`."""
        seen, out, total = set(), [], ZERO
        for a in allocations or []:
            amt = money(a.get("amount"))
            if amt <= 0:
                raise HTTPException(422, "Each allocation must be more than zero")
            aid = a["advance_id"]
            if aid in seen:
                raise HTTPException(422, "An advance appears twice in the allocation")
            seen.add(aid)
            rec = (self.db.query(DeveloperAdvanceRecord).filter(DeveloperAdvanceRecord.id == aid)
                   .with_for_update().populate_existing().first())
            if rec is None or rec.society_id != society_id or rec.developer_id != developer_id:
                raise HTTPException(404, "Advance record not found for this developer")
            if rec.status not in BOOKED_STATUSES:
                raise HTTPException(409, f"The advance of {flat_label(rec.flat)} is {rec.status}: it is not in the books")
            owed = recoverable_outstanding(self.db, rec)
            if amt > owed:
                raise HTTPException(409, f"₹{amt} is more than the developer still owes for {flat_label(rec.flat)} (₹{owed})")
            out.append((rec, amt))
            total += amt
        if limit is not None and total > limit:
            raise HTTPException(409, f"The allocations (₹{total}) are more than the amount available (₹{limit})")
        return out, total

    # ── recording ─────────────────────────────────────────────────────────────

    def record(self, society_id: UUID, developer: Developer, received_on: date, amount: Decimal, user: User, *,
               bank_account_id: Optional[UUID] = None, reference: Optional[str] = None, notes: Optional[str] = None,
               supporting_document: Optional[str] = None, allocations: Optional[List[dict]] = None,
               batch_id: Optional[UUID] = None, idempotency_key: Optional[str] = None, request=None) -> DeveloperRecovery:
        amount = money(amount)
        if amount <= 0:
            raise HTTPException(422, "The amount must be more than zero")
        if not (reference or "").strip():
            raise HTTPException(422, "Give the UTR / cheque number of the developer's payment")
        if received_on > society_today(self.db, society_id):
            raise HTTPException(422, "The payment date cannot be in the future")
        if idempotency_key:
            again = self.db.query(DeveloperRecovery).filter(
                DeveloperRecovery.society_id == society_id, DeveloperRecovery.idempotency_key == idempotency_key).first()
            if again:
                return again
        bank = self.ledger.accounts.resolve_cash_bank(society_id, False, bank_account_id)
        picked, direct = self._check_allocations(society_id, developer.id, allocations or [], amount)
        rc = DeveloperRecovery(
            society_id=society_id, developer_id=developer.id, batch_id=batch_id, recovery_number=self._number(society_id, "DRC"),
            kind="recovery", received_on=received_on, amount=amount, bank_account_id=bank.id, reference=reference.strip(),
            supporting_document=supporting_document, notes=notes, idempotency_key=idempotency_key, created_by=user.id)
        self.db.add(rc)
        self.db.flush()
        lines = [Line(bank, debit=amount, narration=f"Developer payment {reference.strip()}")]
        for rec, amt in picked:
            lines.append(self.ledger.rec_line(rec.flat, society_id, credit=amt, narration=f"Developer recovery {flat_label(rec.flat)}"))
        if amount - direct > 0:
            lines.append(Line(self.ledger.unapplied(society_id), credit=amount - direct,
                              narration="Developer payment not yet allocated to flats"))
        voucher = self.ledger.post(
            society_id, "receipt", received_on, lines,
            narration=f"Received from developer {developer.name} vide {reference.strip()}"
                      + ("" if direct == amount else f" (₹{amount - direct} unapplied)"),
            reference=reference.strip(), source_type=SRC_RECOVERY, source_id=rc.id, user=user)
        rc.voucher_id = voucher.id
        for rec, amt in picked:
            self._allocation(rc, rec, amt, "direct", voucher, voucher.voucher_date, user, MV_RECOVERY)
        record_event(self.db, society_id, "recovery", rc.id, "recorded", user, None, "RECEIVED",
                     f"₹{amount} {reference}; allocated ₹{direct}")
        audit(self.db, AuditAction.CREATE, "DeveloperRecovery", rc.id, user, request,
              new_values={"number": rc.recovery_number, "amount": str(amount), "allocated": str(direct),
                          "voucher": voucher.voucher_number})
        self.db.flush()
        return rc

    def _allocation(self, rc: DeveloperRecovery, rec: DeveloperAdvanceRecord, amt: Decimal, mode: str, voucher: Voucher,
                    on: date, user: User, mv_type: str) -> DeveloperRecoveryAllocation:
        al = DeveloperRecoveryAllocation(
            society_id=rc.society_id, recovery_id=rc.id, advance_id=rec.id, flat_id=rec.flat_id, amount=amt, mode=mode,
            allocated_on=on, voucher_id=voucher.id, allocated_by=user.id)
        self.db.add(al)
        self.db.flush()
        self.ledger.move(rec, voucher, mv_type, recoverable=-amt, source_type=SRC_SETTLEMENT if rc.kind == "settlement" else SRC_RECOVERY,
                         source_id=rc.id, reference=rc.reference, user=user)
        return al

    # ── allocating a bulk payment ─────────────────────────────────────────────

    def allocate(self, recovery_id: UUID, allocations: List[dict], user: User, on: Optional[date] = None, request=None):
        """Allocate (part of) an unapplied payment to flats: Dr Unapplied clearing, Cr each flat's recoverable."""
        rc = self.get(recovery_id, user, lock=True)
        if rc.kind != "recovery" or rc.reversed_at is not None:
            raise HTTPException(409, "Only a standing developer payment can be allocated")
        available = unapplied_amount(self.db, rc)
        if available <= 0:
            raise HTTPException(409, "This payment is already fully allocated")
        picked, total = self._check_allocations(rc.society_id, rc.developer_id, allocations, available)
        if total <= 0:
            raise HTTPException(422, "Allocate at least one flat")
        today = society_today(self.db, rc.society_id)
        on = on or today
        if on < rc.received_on or on > today:
            raise HTTPException(422, "The allocation date must be between the payment date and today")
        lines = [Line(self.ledger.unapplied(rc.society_id), debit=total,
                      narration=f"Allocation of {rc.recovery_number} to flats")]
        for rec, amt in picked:
            lines.append(self.ledger.rec_line(rec.flat, rc.society_id, credit=amt, narration=f"Developer recovery {flat_label(rec.flat)}"))
        voucher = self.ledger.post(
            rc.society_id, "journal", on, lines, narration=f"Allocation of developer payment {rc.recovery_number} ({rc.reference})",
            reference=rc.recovery_number, source_type=SRC_RECOVERY_ALLOCATION, source_id=rc.id, user=user)
        made = [self._allocation(rc, rec, amt, "reclass", voucher, on, user, MV_RECOVERY) for rec, amt in picked]
        record_event(self.db, rc.society_id, "recovery", rc.id, "allocated", user, None, None,
                     f"₹{total} to {len(made)} flat(s); ₹{unapplied_amount(self.db, rc)} still unapplied")
        audit(self.db, AuditAction.UPDATE, "DeveloperRecovery", rc.id, user, request,
              new_values={"allocated": str(total), "voucher": voucher.voucher_number})
        self.db.flush()
        return rc

    def reverse_allocation(self, allocation_id: UUID, reason: str, user: User, request=None):
        """Undo one allocation made from the unapplied balance: the money goes back to unapplied, the flat owes it again."""
        al = self.db.query(DeveloperRecoveryAllocation).filter(DeveloperRecoveryAllocation.id == allocation_id).with_for_update().first()
        if al is None:
            raise HTTPException(404, "Allocation not found")
        scoped(user, al.society_id)
        if al.mode != "reclass":
            raise HTTPException(409, "This amount was allocated when the payment was received: reverse the whole payment instead")
        if al.reversed_at is not None:
            return al
        if not (reason or "").strip():
            raise HTTPException(422, "Give the reason for the reversal")
        rc = self.get(al.recovery_id, user, lock=True)
        rec = self.db.get(DeveloperAdvanceRecord, al.advance_id)
        original = self.db.get(Voucher, al.voucher_id)
        amt = money(al.amount)
        lines = [Line(self.ledger.unapplied(rc.society_id), credit=amt, narration="Allocation reversed"),
                 self.ledger.rec_line(rec.flat, rc.society_id, debit=amt, narration=f"Allocation reversed {flat_label(rec.flat)}")]
        rev = self.ledger.reverse_lines(original, lines, f"{flat_label(rec.flat)} — {reason}", user)
        al.reversed_at, al.reversal_reason, al.reversal_voucher_id = datetime.utcnow(), reason, rev.id
        self.ledger.move(rec, rev, MV_RECOVERY_REVERSAL, recoverable=amt, source_type=SRC_RECOVERY, source_id=rc.id,
                         reference=rc.reference, user=user)
        record_event(self.db, rc.society_id, "recovery", rc.id, "allocation_reversed", user, None, None, reason)
        audit(self.db, AuditAction.UPDATE, "DeveloperRecoveryAllocation", al.id, user, request, notes=reason)
        self.db.flush()
        return al

    def reverse(self, recovery_id: UUID, reason: str, user: User, request=None) -> DeveloperRecovery:
        """Undo a developer payment (a bounced cheque, a wrong entry) or a settlement, with a mirror voucher."""
        rc = self.get(recovery_id, user, lock=True)
        if rc.reversed_at is not None:
            return rc
        if not (reason or "").strip():
            raise HTTPException(422, "Give the reason for the reversal")
        later = self.db.query(func.count(DeveloperRecoveryAllocation.id)).filter(
            DeveloperRecoveryAllocation.recovery_id == rc.id, DeveloperRecoveryAllocation.mode == "reclass",
            DeveloperRecoveryAllocation.reversed_at.is_(None)).scalar()
        if later:
            raise HTTPException(409, "Reverse the later allocations of this payment first")
        original = self.db.get(Voucher, rc.voucher_id)
        rev = self.ledger.mirror(original, f"{rc.recovery_number} — {reason}", user)
        now = datetime.utcnow()
        direct = self.db.query(DeveloperRecoveryAllocation).filter(
            DeveloperRecoveryAllocation.recovery_id == rc.id, DeveloperRecoveryAllocation.reversed_at.is_(None)).all()
        mv = MV_SETTLEMENT_REVERSAL if rc.kind == "settlement" else MV_RECOVERY_REVERSAL
        for al in direct:
            al.reversed_at, al.reversal_reason, al.reversal_voucher_id = now, reason, rev.id
            self.ledger.move(self.db.get(DeveloperAdvanceRecord, al.advance_id), rev, mv, recoverable=money(al.amount),
                             source_type=SRC_RECOVERY, source_id=rc.id, reference=rc.reference, user=user)
        rc.reversed_at, rc.reversed_by, rc.reversal_reason, rc.reversal_voucher_id = now, user.id, reason, rev.id
        record_event(self.db, rc.society_id, "recovery", rc.id, "reversed", user, None, "REVERSED", reason)
        audit(self.db, AuditAction.UPDATE, "DeveloperRecovery", rc.id, user, request, notes=reason,
              new_values={"reversal_voucher": rev.voucher_number})
        self.db.flush()
        return rc

    # ── authorised settlement / write-off ─────────────────────────────────────

    def settle(self, society_id: UUID, developer: Developer, on: date, user: User, *, allocations: List[dict],
               reference: str, reason: str, supporting_document: Optional[str] = None,
               settlement_account_id: Optional[UUID] = None, idempotency_key: Optional[str] = None, request=None):
        """A documented settlement or write-off of what the developer owes (an agreement, a set-off, a waiver): reduces
        the recoverable without any bank receipt. Needs the approver permission (checked by the route), a reference
        and a reason."""
        if not (reference or "").strip() or not (reason or "").strip():
            raise HTTPException(422, "A settlement needs its agreement reference and the reason")
        if not supporting_document:
            raise HTTPException(422, "A settlement needs its supporting document reference")
        if on > society_today(self.db, society_id):
            raise HTTPException(422, "The settlement date cannot be in the future")
        if idempotency_key:
            again = self.db.query(DeveloperRecovery).filter(
                DeveloperRecovery.society_id == society_id, DeveloperRecovery.idempotency_key == idempotency_key).first()
            if again:
                return again
        picked, total = self._check_allocations(society_id, developer.id, allocations, None)
        if total <= 0:
            raise HTTPException(422, "Name the flats the settlement applies to")
        if settlement_account_id:
            acc = self.db.get(Account, settlement_account_id)
            if acc is None or acc.society_id != society_id or not acc.is_active or acc.is_cash_or_bank:
                raise HTTPException(422, "Choose an active, non-bank ledger of this society for the settlement")
        else:
            acc = self.ledger.accounts.system_account(society_id, "misc_expenses")
        rc = DeveloperRecovery(
            society_id=society_id, developer_id=developer.id, recovery_number=self._number(society_id, "DSE"), kind="settlement",
            received_on=on, amount=total, settlement_account_id=acc.id, reference=reference.strip(), notes=reason,
            supporting_document=supporting_document, idempotency_key=idempotency_key, created_by=user.id)
        self.db.add(rc)
        self.db.flush()
        lines = [Line(acc, debit=total, narration=f"Developer settlement {reference.strip()}")]
        for rec, amt in picked:
            lines.append(self.ledger.rec_line(rec.flat, society_id, credit=amt, narration=f"Settlement {flat_label(rec.flat)}"))
        voucher = self.ledger.post(
            society_id, "journal", on, lines,
            narration=f"Settlement with developer {developer.name} vide {reference.strip()}: {reason}",
            reference=reference.strip(), source_type=SRC_SETTLEMENT, source_id=rc.id, user=user)
        rc.voucher_id = voucher.id
        for rec, amt in picked:
            self._allocation(rc, rec, amt, "direct", voucher, voucher.voucher_date, user, MV_SETTLEMENT)
        record_event(self.db, society_id, "recovery", rc.id, "settled", user, None, "SETTLED", f"₹{total} {reference}: {reason}")
        audit(self.db, AuditAction.APPROVE, "DeveloperRecovery", rc.id, user, request,
              new_values={"number": rc.recovery_number, "amount": str(total), "voucher": voucher.voucher_number}, notes=reason)
        self.db.flush()
        return rc
