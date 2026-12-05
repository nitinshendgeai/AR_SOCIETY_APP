from datetime import date, timedelta
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access, resolve_create_society_id
from app.models.audit_log import AuditAction
from app.models.society import Society
from app.models.user import User
from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from app.modules.billing.models.billing import PaymentReceipt
from app.modules.cheque_register.models.cheque import (
    ISSUED_STATUSES, RECEIVED_STATUSES, STALE_DAYS, STATUS_LABELS, Cheque, ChequeBook,
)
from app.modules.cheque_register.schemas.cheque import (
    ActionIn, BookIn, BookOut, ChequeIn, ChequeOut, RegisterOut, StatusTotal,
)
from app.services.audit_service import AuditService

ZERO = Decimal("0.00")
OPEN = {"issued": ("issued",), "received": ("held", "deposited")}
# action -> (direction, from statuses, new status)
ACTIONS = {
    "deposit": ("received", ("held",), "deposited"),
    "clear":   (None, ("issued", "deposited"), "cleared"),
    "bounce":  ("received", ("deposited", "held"), "bounced"),
    "return":  ("received", ("held", "bounced"), "returned"),
    "cancel":  ("issued", ("issued",), "cancelled"),
    "stop":    ("issued", ("issued",), "stopped"),
}


class ChequeService:
    def __init__(self, db: Session):
        self.db = db

    def _log(self, action, obj, user, request=None, **kw):
        AuditService.log(db=self.db, action=action, module="cheque_register", entity_id=str(obj.id), entity_type=type(obj).__name__,
                         user=user, request=request, **kw)

    # ── cheque books ─────────────────────────────────────────────────────────

    def _book(self, book_id: UUID, user: User) -> ChequeBook:
        b = self.db.get(ChequeBook, book_id)
        if b is None:
            raise HTTPException(404, "Cheque book not found")
        assert_society_access(user, b.society_id)
        return b

    def _book_out(self, b: ChequeBook) -> BookOut:
        rows = self.db.query(Cheque).filter(Cheque.cheque_book_id == b.id).all()
        nums = {int(c.cheque_number): c for c in rows if c.cheque_number.isdigit()}
        top = max(nums) if nums else None
        skipped = [n for n in range(b.first_number, top) if n not in nums] if top else []
        free = [n for n in range(b.first_number, b.last_number + 1) if n not in nums]
        cancelled = sum(1 for c in rows if c.status in ("cancelled", "stopped"))
        nxt = next((n for n in free if top is None or n > top), None)
        return BookOut(id=b.id, bank_name=b.bank_name, account_label=b.account_label, account_id=b.account_id,
                       first_number=b.first_number, last_number=b.last_number, received_on=b.received_on, status=b.status,
                       notes=b.notes, leaves=b.last_number - b.first_number + 1, used=len(nums), cancelled=cancelled,
                       remaining=len(free), next_number=nxt if b.status == "active" else None, skipped=skipped)

    def create_book(self, data: BookIn, user: User, request=None) -> BookOut:
        society_id = resolve_create_society_id(user, data.society_id)
        if data.account_id:
            a = self.db.get(Account, data.account_id)
            if a is None or a.society_id != society_id:
                raise HTTPException(404, "Ledger account not found")
        clash = self.db.query(ChequeBook).filter(
            ChequeBook.society_id == society_id, ChequeBook.bank_name == data.bank_name, ChequeBook.status != "void",
            ChequeBook.first_number <= data.last_number, ChequeBook.last_number >= data.first_number).first()
        if clash:
            raise HTTPException(409, f"These numbers overlap a {clash.bank_name} cheque book ({clash.first_number} to {clash.last_number})")
        b = ChequeBook(society_id=society_id, created_by=user.id, account_id=data.account_id, bank_name=data.bank_name,
                       account_label=data.account_label, first_number=data.first_number, last_number=data.last_number,
                       received_on=data.received_on, notes=data.notes, status="active")
        self.db.add(b)
        self.db.flush()
        self._log(AuditAction.CREATE, b, user, request, new_values={"bank": b.bank_name, "from": b.first_number, "to": b.last_number})
        self.db.commit()
        return self._book_out(b)

    def books(self, society_id: UUID, user: User, status: Optional[str]) -> List[BookOut]:
        assert_society_access(user, society_id)
        q = self.db.query(ChequeBook).filter(ChequeBook.society_id == society_id)
        if status:
            q = q.filter(ChequeBook.status == status)
        return [self._book_out(b) for b in q.order_by(ChequeBook.bank_name, ChequeBook.first_number).all()]

    def close_book(self, book_id: UUID, user: User, request=None) -> BookOut:
        b = self._book(book_id, user)
        b.status = "closed"
        self._log(AuditAction.UPDATE, b, user, request, new_values={"closed": True})
        self.db.commit()
        return self._book_out(b)

    # ── presenting ───────────────────────────────────────────────────────────

    def _out(self, c: Cheque, as_of: date) -> ChequeOut:
        post_dated = c.direction == "received" and c.status == "held" and c.cheque_date > as_of
        ready = c.direction == "received" and c.status == "held" and c.cheque_date <= as_of
        stale = c.direction == "issued" and c.status == "issued" and as_of > c.cheque_date + timedelta(days=STALE_DAYS)
        bank_cleared = None
        if c.voucher_id and c.status in ("issued", "deposited"):
            bank_cleared = self.db.query(func.min(VoucherEntry.cleared_date)).filter(
                VoucherEntry.voucher_id == c.voucher_id, VoucherEntry.cleared_date.isnot(None)).scalar()
        reversed_ = None
        if c.status == "bounced" and c.receipt_id:
            r = self.db.get(PaymentReceipt, c.receipt_id)
            reversed_ = bool(r and r.is_reversed)
        return ChequeOut(
            id=c.id, direction=c.direction, cheque_book_id=c.cheque_book_id, flat_id=c.flat_id, voucher_id=c.voucher_id,
            receipt_id=c.receipt_id, cheque_number=c.cheque_number, cheque_date=c.cheque_date, bank_name=c.bank_name,
            party_name=c.party_name, amount=c.amount, purpose=c.purpose, status=c.status, status_label=STATUS_LABELS[c.status],
            status_date=c.status_date, deposited_on=c.deposited_on, cleared_on=c.cleared_on, status_note=c.status_note,
            bounce_charge=c.bounce_charge, post_dated=post_dated, ready_to_deposit=ready, stale=stale,
            age_days=max((as_of - c.cheque_date).days, 0), bank_cleared_on=bank_cleared, receipt_reversed=reversed_)

    def _cheque(self, cid: UUID, user: User) -> Cheque:
        c = self.db.get(Cheque, cid)
        if c is None:
            raise HTTPException(404, "Cheque not found")
        assert_society_access(user, c.society_id)
        return c

    def get(self, cid: UUID, user: User) -> ChequeOut:
        return self._out(self._cheque(cid, user), date.today())

    # ── recording ────────────────────────────────────────────────────────────

    def _links(self, data: ChequeIn, society_id: UUID) -> None:
        if data.voucher_id:
            v = self.db.get(Voucher, data.voucher_id)
            if v is None or v.society_id != society_id:
                raise HTTPException(404, "Voucher not found")
        if data.receipt_id:
            r = self.db.get(PaymentReceipt, data.receipt_id)
            if r is None or r.society_id != society_id:
                raise HTTPException(404, "Receipt not found")

    def _in_book(self, data: ChequeIn, society_id: UUID, except_id: Optional[UUID] = None):
        """Return (book, bank_name) for an issued cheque: the number must be a leaf of the book and used once."""
        if data.cheque_book_id is None:
            return None, data.bank_name
        b = self.db.get(ChequeBook, data.cheque_book_id)
        if b is None or b.society_id != society_id:
            raise HTTPException(404, "Cheque book not found")
        if b.status != "active":
            raise HTTPException(409, "This cheque book is closed")
        if not data.cheque_number.isdigit() or not (b.first_number <= int(data.cheque_number) <= b.last_number):
            raise HTTPException(422, f"Cheque number must be between {b.first_number} and {b.last_number} for this book")
        used = self.db.query(Cheque).filter(Cheque.cheque_book_id == b.id)
        if except_id:
            used = used.filter(Cheque.id != except_id)
        if any(x.cheque_number.isdigit() and int(x.cheque_number) == int(data.cheque_number) for x in used.all()):
            raise HTTPException(409, f"Cheque {data.cheque_number} of this book is already in the register")
        return b, b.bank_name

    def _no_duplicate(self, society_id, direction, bank, number, party, except_id=None):
        q = self.db.query(Cheque).filter(Cheque.society_id == society_id, Cheque.direction == direction,
                                         Cheque.bank_name == bank, Cheque.cheque_number == number)
        if direction == "received":      # the same cheque number can recur across different drawers
            q = q.filter(func.lower(Cheque.party_name) == party.lower())
        if except_id:
            q = q.filter(Cheque.id != except_id)
        if q.first():
            raise HTTPException(409, f"{bank} cheque {number} is already in the register")

    def create(self, data: ChequeIn, user: User, request=None) -> ChequeOut:
        society_id = resolve_create_society_id(user, data.society_id)
        self._links(data, society_id)
        number = data.cheque_number
        if data.direction == "issued":
            book, bank = self._in_book(data, society_id)
        else:
            if data.cheque_book_id:
                raise HTTPException(422, "A received cheque does not belong to a cheque book")
            book, bank = None, data.bank_name
        self._no_duplicate(society_id, data.direction, bank, number, data.party_name)
        c = Cheque(society_id=society_id, created_by=user.id, direction=data.direction, cheque_book_id=book.id if book else None,
                   flat_id=data.flat_id, voucher_id=data.voucher_id, receipt_id=data.receipt_id, cheque_number=number,
                   cheque_date=data.cheque_date, bank_name=bank, party_name=data.party_name, amount=data.amount,
                   purpose=data.purpose, status="issued" if data.direction == "issued" else "held")
        self.db.add(c)
        self.db.flush()
        self._log(AuditAction.CREATE, c, user, request,
                  new_values={"direction": c.direction, "number": c.cheque_number, "amount": str(c.amount), "party": c.party_name})
        self.db.commit()
        return self._out(c, date.today())

    def update(self, cid: UUID, data: ChequeIn, user: User, request=None) -> ChequeOut:
        c = self._cheque(cid, user)
        if c.status not in OPEN[c.direction] or c.status == "deposited":
            raise HTTPException(409, f"A {c.status} cheque cannot be changed")
        if data.direction != c.direction:
            raise HTTPException(422, "The direction of a cheque cannot be changed")
        self._links(data, c.society_id)
        number = data.cheque_number
        if c.direction == "issued":
            book, bank = self._in_book(data, c.society_id, c.id)
            c.cheque_book_id = book.id if book else None
        else:
            bank = data.bank_name
        self._no_duplicate(c.society_id, c.direction, bank, number, data.party_name, c.id)
        c.cheque_number, c.bank_name, c.party_name, c.cheque_date, c.amount, c.purpose = (
            number, bank, data.party_name, data.cheque_date, data.amount, data.purpose)
        c.flat_id, c.voucher_id, c.receipt_id = data.flat_id, data.voucher_id, data.receipt_id
        self._log(AuditAction.UPDATE, c, user, request, new_values={"number": c.cheque_number, "amount": str(c.amount)})
        self.db.commit()
        return self._out(c, date.today())

    def act(self, cid: UUID, data: ActionIn, user: User, request=None) -> ChequeOut:
        c = self._cheque(cid, user)
        today = date.today()
        on = data.on or today
        if data.action == "reopen":
            if c.status not in ("cancelled", "stopped", "returned", "bounced"):
                raise HTTPException(409, "Only a cancelled, stopped, returned or bounced cheque can be reopened")
            if c.direction == "issued":
                raise HTTPException(409, "A cancelled or stopped cheque is not reissued: record a new cheque")
            c.status, c.status_date, c.status_note, c.bounce_charge, c.deposited_on, c.cleared_on = "held", on, data.note, None, None, None
        else:
            direction, allowed, new = ACTIONS[data.action]
            if direction and direction != c.direction:
                raise HTTPException(409, f"A {c.direction} cheque cannot be {new.replace('_', ' ')}")
            if c.status not in allowed:
                raise HTTPException(409, f"A {STATUS_LABELS[c.status].lower()} cheque cannot be marked {STATUS_LABELS[new].lower()}")
            if on > today and data.action != "deposit":
                raise HTTPException(422, "The date cannot be in the future")
            if on < c.cheque_date and data.action in ("clear", "bounce") and c.direction == "issued":
                raise HTTPException(422, "A cheque cannot clear before its date")
            if data.action in ("bounce", "cancel", "stop", "return") and not data.note:
                raise HTTPException(422, "Say why")
            if data.action == "deposit" and on < c.cheque_date:
                raise HTTPException(422, "A post-dated cheque cannot be deposited before the date on it")
            if data.action == "bounce" and c.deposited_on and on < c.deposited_on:
                raise HTTPException(422, "A cheque cannot bounce before it was deposited")
            c.status, c.status_date = new, on
            if data.note:
                c.status_note = data.note
            if data.action == "deposit":
                c.deposited_on = on
            elif data.action == "clear":
                c.cleared_on = on
                if c.direction == "received" and not c.deposited_on:
                    c.deposited_on = on
            elif data.action == "bounce":
                c.bounce_charge = data.bounce_charge
        self._log(AuditAction.UPDATE, c, user, request, new_values={"action": data.action, "status": c.status, "on": str(on)})
        self.db.commit()
        return self._out(c, today)

    # ── the register ─────────────────────────────────────────────────────────

    def register(self, society_id: UUID, user: User, direction: str, status: Optional[str], search: Optional[str],
                 frm: Optional[date], to: Optional[date], book_id: Optional[UUID], as_of: Optional[date]) -> RegisterOut:
        assert_society_access(user, society_id)
        as_of = as_of or date.today()
        base = self.db.query(Cheque).filter(Cheque.society_id == society_id, Cheque.direction == direction)
        if book_id:
            base = base.filter(Cheque.cheque_book_id == book_id)
        if frm:
            base = base.filter(Cheque.cheque_date >= frm)
        if to:
            base = base.filter(Cheque.cheque_date <= to)
        if search:
            like = f"%{search.strip()}%"
            base = base.filter((Cheque.party_name.ilike(like)) | (Cheque.cheque_number.ilike(like)) | (Cheque.purpose.ilike(like)))
        everything = base.order_by(Cheque.cheque_date.desc(), Cheque.cheque_number.desc()).all()
        outs = [self._out(c, as_of) for c in everything]
        order = ISSUED_STATUSES if direction == "issued" else RECEIVED_STATUSES
        totals = []
        for s in order:
            part = [o for o in outs if o.status == s]
            totals.append(StatusTotal(status=s, label=STATUS_LABELS[s], count=len(part), amount=sum((o.amount for o in part), ZERO)))
        if status == "open":
            rows = [o for o in outs if o.status in OPEN[direction]]
        elif status == "stale":
            rows = [o for o in outs if o.stale]
        elif status == "ready":
            rows = [o for o in outs if o.ready_to_deposit]
        elif status == "post_dated":
            rows = [o for o in outs if o.post_dated]
        elif status:
            rows = [o for o in outs if o.status == status]
        else:
            rows = outs
        open_ = [o for o in outs if o.status in OPEN[direction]]
        return RegisterOut(direction=direction, as_of=as_of, rows=rows, totals=totals, open_count=len(open_),
                           open_amount=sum((o.amount for o in open_), ZERO), stale_count=sum(1 for o in outs if o.stale),
                           post_dated_count=sum(1 for o in outs if o.post_dated), ready_count=sum(1 for o in outs if o.ready_to_deposit))

    def pdf(self, society_id: UUID, user: User, direction: str, status: Optional[str], as_of: Optional[date]):
        from app.modules.cheque_register.services.cheque_pdf import generate_register_pdf
        reg = self.register(society_id, user, direction, status, None, None, None, None, as_of)
        return generate_register_pdf(reg, self.db.get(Society, society_id), status)
