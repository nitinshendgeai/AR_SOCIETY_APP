"""
Credit notes (CreditNote): a credit to one flat against a charge already billed to it.

Raised by a manager or admin, it does nothing until a different admin or committee member approves it — never one for
their own flat. Approval posts it to the books (Dr the charge's income or fund ledger and any GST, Cr Members' Dues)
and sets it off against the flat's unpaid bills, oldest first; what is left is taken by the next bills as they are
issued. No money moves and no receipt is made. Cancelling it puts the bills back and voids the posting; cancelling a
bill it was set off on returns that part to the note. Bills of a financial year whose books are closed can't be credited.
"""
from datetime import datetime
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.tenant_scope import resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.notification import NotificationChannel, NotificationType
from app.models.resident import Resident
from app.models.user import User
from app.modules.accounts.services.accounts_service import AccountsService, Line
from app.modules.accounts.services.chart_of_accounts import bill_line_ledger_key
from app.modules.billing.models.billing import (
    BillStatus, CreditNote, CreditNoteAdjustment, InvoiceLineItem, MaintenanceBill,
)
from app.modules.billing.services.bill_locks import lock_bills
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService
from app.utils.local_time import society_today

ZERO = Decimal("0.00")
PENDING, APPROVED, REJECTED, CANCELLED = "pending", "approved", "rejected", "cancelled"
BILLED = (BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.PAID, BillStatus.OVERDUE)
OPEN = (BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.OVERDUE)


def _money(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"))


class CreditNoteService:

    def __init__(self, db: Session):
        self.db = db

    # ── what can be credited ──────────────────────────────────────────────────

    def _flat(self, society_id: UUID, flat_id: UUID) -> Flat:
        flat = self.db.get(Flat, flat_id)
        if flat is None or not flat.wing or flat.wing.society_id != society_id:
            raise HTTPException(422, "Flat not found in this society")
        return flat

    def creditable(self, society_id: UUID, flat_id: UUID, except_note: Optional[UUID] = None) -> List[dict]:
        """The charges billed to the flat (in financial years still open), and how much of each can still be credited."""
        from app.modules.accounts.services.postings import AccountPostings
        postings, accounts = AccountPostings(self.db), AccountsService(self.db)
        bills = (self.db.query(MaintenanceBill)
                 .filter(MaintenanceBill.society_id == society_id, MaintenanceBill.flat_id == flat_id,
                         MaintenanceBill.bill_status.in_(BILLED)).all())
        heads: dict = {}
        for bill in bills:
            if accounts.is_closed(society_id, bill.bill_date) or \
                    postings.active_voucher("maintenance_bill", bill.id) is None:
                continue
            for li in bill.line_items:
                ledger = postings.stored_ledger(society_id, li) or postings._configured_ledger(society_id, li)
                if ledger is None:
                    ledger = accounts.system_account(
                        society_id, bill_line_ledger_key(li, postings._element_code(society_id, li.description)))
                row = heads.setdefault((li.description, ledger.id), {
                    "head": li.description, "ledger_id": ledger.id, "ledger_name": ledger.name,
                    "billed": ZERO, "tax": ZERO, "bills": []})
                row["billed"] += _money(li.amount) + _money(li.tax_amount)
                row["tax"] += _money(li.tax_amount)
                row["bills"].append(bill.invoice_number)
        notes = self.db.query(CreditNote).filter(
            CreditNote.society_id == society_id, CreditNote.flat_id == flat_id,
            CreditNote.status.in_((PENDING, APPROVED))).all()
        for row in heads.values():
            used = sum((_money(n.amount) for n in notes
                        if n.id != except_note and n.head == row["head"] and n.ledger_id == row["ledger_id"]
                        and not accounts.is_closed(society_id, n.approved_on or n.created_at.date())), ZERO)
            row["credited"] = used
            row["available"] = max(row["billed"] - used, ZERO)
        return sorted(heads.values(), key=lambda r: r["head"])

    def _check_amount(self, society_id, flat_id, head, ledger_id, amount, except_note=None) -> dict:
        row = next((r for r in self.creditable(society_id, flat_id, except_note)
                    if r["head"] == head and r["ledger_id"] == ledger_id), None)
        if row is None:
            raise HTTPException(422, f"'{head}' has not been billed to this flat in an open financial year")
        if amount > row["available"]:
            raise HTTPException(422, f"Only Rs. {row['available']} of '{head}' can still be credited to this flat")
        return row

    # ── raising and deciding ──────────────────────────────────────────────────

    def get(self, note_id: UUID, user: Optional[User] = None, lock: bool = False) -> CreditNote:
        note = self.db.get(CreditNote, note_id, with_for_update=lock, populate_existing=lock)
        if note is None or not note.is_active or (user is not None and user.society_id is not None
                                                  and note.society_id != user.society_id):
            raise HTTPException(404, "Credit note not found")
        return note

    def list_for_society(self, society_id: UUID, status: Optional[str] = None,
                         flat_id: Optional[UUID] = None) -> List[CreditNote]:
        q = self.db.query(CreditNote).filter(CreditNote.society_id == society_id,
                                             CreditNote.is_active == True)  # noqa: E712
        if status:
            q = q.filter(CreditNote.status == status)
        if flat_id:
            q = q.filter(CreditNote.flat_id == flat_id)
        return q.order_by(CreditNote.created_at.desc(), CreditNote.number.desc()).all()

    def create(self, data: dict, user: User, request=None) -> CreditNote:
        society_id = resolve_create_society_id(user, data["society_id"])
        flat = self._flat(society_id, data["flat_id"])
        amount = _money(data["amount"])
        row = self._check_amount(society_id, flat.id, data["head"], data["ledger_id"], amount)
        # numbered in order; the unique constraint refuses the loser of two raised at the same instant
        count = self.db.query(func.count(CreditNote.id)).filter(CreditNote.society_id == society_id).scalar() or 0
        note = CreditNote(
            society_id=society_id, flat_id=flat.id, number=f"CN-{count + 1:04d}", head=row["head"],
            ledger_id=row["ledger_id"], amount=amount,
            tax_amount=_money(amount * row["tax"] / row["billed"]) if row["billed"] else ZERO,
            reason=data["reason"], bill_reference=data.get("bill_reference"), created_by=user.id)
        self.db.add(note)
        self.db.flush()
        self._audit(AuditAction.CREATE, note, user, request, amount=str(amount), head=note.head, reason=note.reason)
        self.db.commit()
        self.db.refresh(note)
        return note

    def may_decide(self, note: CreditNote, user: User) -> Optional[str]:
        """None when this person may approve the note, else why not."""
        if note.created_by == user.id:
            return "A different person has to approve the credit note you raised"
        own = self.db.query(Resident.id).filter(Resident.user_id == user.id, Resident.flat_id == note.flat_id,
                                                Resident.is_active == True).first()  # noqa: E712
        if own:
            return "You can't approve a credit note for your own flat"
        return None

    def approve(self, note_id: UUID, user: User, request=None) -> CreditNote:
        note = self.get(note_id, user, lock=True)
        if note.status != PENDING:
            raise HTTPException(409, f"This credit note is already {note.status}")
        refused = self.may_decide(note, user)
        if refused:
            raise HTTPException(403, refused)
        self._check_amount(note.society_id, note.flat_id, note.head, note.ledger_id, _money(note.amount), note.id)
        note.status, note.decided_by, note.decided_at = APPROVED, user.id, datetime.utcnow()
        note.approved_on = society_today(self.db, note.society_id)
        note.voucher_id = self._post(note, user).id
        self.db.flush()
        self.apply_to_open(note.flat_id, user)
        self._tell_flat(note)
        self._audit(AuditAction.UPDATE, note, user, request, status=APPROVED, amount=str(note.amount))
        self.db.commit()
        self.db.refresh(note)
        return note

    def reject(self, note_id: UUID, reason: str, user: User, request=None) -> CreditNote:
        note = self.get(note_id, user, lock=True)
        if note.status != PENDING:
            raise HTTPException(409, f"This credit note is already {note.status}")
        self._close(note, REJECTED, reason, user, request)
        self.db.commit()
        self.db.refresh(note)
        return note

    def cancel(self, note_id: UUID, reason: str, user: User, request=None) -> CreditNote:
        """Withdraw an approved credit note: the bills it was set off on owe that amount again."""
        note = self.get(note_id, user, lock=True)
        if note.status != APPROVED:
            raise HTTPException(409, "Only an approved credit note can be cancelled; reject one still waiting")
        live = [a for a in note.adjustments if a.reversed_at is None]
        bills = lock_bills(self.db, [a.bill_id for a in live]) if live else {}
        for adj in live:
            self._reverse(adj, bills[adj.bill_id], reason, user)
        from app.modules.accounts.models.accounts import Voucher
        voucher = self.db.get(Voucher, note.voucher_id) if note.voucher_id else None
        if voucher is not None:
            AccountsService(self.db).void(voucher, f"Credit note {note.number} cancelled: {reason}", user)
        self._close(note, CANCELLED, reason, user, request)
        self.db.flush()
        # the bills that opened again may be met by another credit note or the member's advance
        self.apply_to_open(note.flat_id, user)
        from app.modules.billing.services.allocations import PaymentAllocator
        PaymentAllocator(self.db).apply_credit(note.flat_id, user)
        self.db.commit()
        self.db.refresh(note)
        return note

    def _close(self, note, status, reason, user, request) -> None:
        note.status, note.closed_by, note.closed_at, note.close_reason = status, user.id, datetime.utcnow(), reason
        self._audit(AuditAction.UPDATE, note, user, request, status=status, reason=reason)

    def _post(self, note: CreditNote, user: User):
        from app.modules.accounts.services.postings import AccountPostings
        accounts = AccountsService(self.db)
        dues = accounts.system_account(note.society_id, "members_dues")
        tax = _money(note.tax_amount)
        lines = [Line(note.ledger, debit=_money(note.amount) - tax)]
        if tax:
            lines.append(Line(accounts.system_account(note.society_id, "gst_payable"), debit=tax))
        lines.append(Line(dues, credit=_money(note.amount), flat_id=note.flat_id))
        flat = note.flat
        return AccountPostings(self.db)._post(
            note.society_id, "journal", note.approved_on, lines,
            narration=f"Credit note {note.number} — {flat.wing.name} {flat.flat_number}: {note.head} ({note.reason})",
            reference=note.number, source_type="credit_note", source_id=note.id, user=user)

    # ── setting off against bills ─────────────────────────────────────────────

    def unused(self, flat_id: UUID, lock: bool = False) -> List[tuple]:
        """(note, what is left of it) for the flat's approved credit notes, oldest first."""
        q = (self.db.query(CreditNote)
             .filter(CreditNote.flat_id == flat_id, CreditNote.status == APPROVED)
             .order_by(CreditNote.approved_on, CreditNote.number))
        if lock:
            q = q.with_for_update().populate_existing()
        out = []
        for note in q.all():
            used = self.db.query(func.coalesce(func.sum(CreditNoteAdjustment.amount), 0)).filter(
                CreditNoteAdjustment.note_id == note.id, CreditNoteAdjustment.reversed_at.is_(None)).scalar()
            left = _money(note.amount) - _money(used)
            if left > 0:
                out.append((note, left))
        return out

    def adjust_bill(self, bill: MaintenanceBill, user: Optional[User] = None) -> Decimal:
        """Set the flat's unused credit off against this bill; returns how much."""
        from app.modules.accounts.services.postings import AccountPostings
        from app.modules.developer_advance.services.adjustment import AdjustmentEngine
        bill = lock_bills(self.db, [bill.id]).get(bill.id, bill)
        if (bill.bill_status not in OPEN or _money(bill.outstanding) <= 0
                or AccountPostings(self.db).active_voucher("maintenance_bill", bill.id) is None):
            return ZERO
        total = ZERO
        for note, left in self.unused(bill.flat_id, lock=True):
            amount = min(left, _money(bill.outstanding))
            if amount <= 0:
                break
            self.db.add(CreditNoteAdjustment(
                society_id=bill.society_id, note_id=note.id, bill_id=bill.id, flat_id=bill.flat_id, amount=amount,
                adjusted_on=society_today(self.db, bill.society_id)))
            AdjustmentEngine(self.db)._apply_to_bill(bill, amount, +1, user)
            self.db.flush()
            total += amount
        return total

    def apply_to_open(self, flat_id: UUID, user: Optional[User] = None) -> None:
        if not self.unused(flat_id):
            return
        bills = (self.db.query(MaintenanceBill)
                 .filter(MaintenanceBill.flat_id == flat_id, MaintenanceBill.bill_status.in_(OPEN),
                         MaintenanceBill.outstanding > 0)
                 .order_by(MaintenanceBill.bill_date, MaintenanceBill.due_date, MaintenanceBill.created_at).all())
        for bill in bills:
            self.adjust_bill(bill, user)

    def live_on_bill(self, bill_id: UUID) -> List[CreditNoteAdjustment]:
        return (self.db.query(CreditNoteAdjustment)
                .filter(CreditNoteAdjustment.bill_id == bill_id, CreditNoteAdjustment.reversed_at.is_(None))
                .order_by(CreditNoteAdjustment.created_at).all())

    def on_bill(self, bill_id: UUID) -> Decimal:
        return sum((_money(a.amount) for a in self.live_on_bill(bill_id)), ZERO)

    def reverse_for_bill(self, bill: MaintenanceBill, reason: str, user: Optional[User]) -> None:
        for adj in self.live_on_bill(bill.id):
            self._reverse(adj, bill, reason, user)

    def _reverse(self, adj: CreditNoteAdjustment, bill: MaintenanceBill, reason: str, user: Optional[User]) -> None:
        from app.modules.developer_advance.services.adjustment import AdjustmentEngine
        adj.reversed_at, adj.reversal_reason = datetime.utcnow(), reason
        AdjustmentEngine(self.db)._apply_to_bill(bill, _money(adj.amount), -1, user)
        self.db.flush()

    # ── helpers ───────────────────────────────────────────────────────────────

    def _tell_flat(self, note: CreditNote) -> None:
        users = {r.user_id for r in self.db.query(Resident).filter(
            Resident.flat_id == note.flat_id, Resident.is_active == True,  # noqa: E712
            Resident.user_id.isnot(None))}
        for user_id in users:
            NotificationService.send(
                db=self.db, user_id=user_id, title=f"Credit Note {note.number}",
                body=f"Rs. {note.amount} credited to your flat for {note.head}.",
                type=NotificationType.INFO, channel=NotificationChannel.IN_APP,
                module="billing", entity_id=str(note.id), commit=False)

    def _audit(self, action, note, user, request, **values) -> None:
        AuditService.log(db=self.db, action=action, module="billing", entity_id=str(note.id),
                         entity_type="CreditNote", user=user, request=request, commit=False,
                         new_values={"number": note.number, **values})
