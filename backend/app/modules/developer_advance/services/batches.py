"""The migration workflow of developer advance records.

  import (IMPORTED, provisional) → verify against documents (UNDER_REVIEW) → submit with reconciled control totals
  (PENDING_ACCEPTANCE) → handover acceptance recorded → approve (APPROVED, by someone other than the person who
  prepared it) → preview the vouchers → post (POSTED) → used for automatic adjustment.

Nothing reaches the books, and no bill is adjusted, before the post step. Posting is one transaction: one balanced
Journal voucher for the whole batch with a Dr Developer Recoverable / Cr Resident Advance Liability pair per record,
the flat on every line; any failure rolls it all back, and a posted batch cannot be posted again."""
from datetime import date, datetime
from decimal import Decimal
from typing import Iterable, List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.models.audit_log import AuditAction
from app.models.flat import Flat
from app.models.resident import Resident
from app.models.user import User
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.accounts_service import Line, fiscal_year
from app.modules.developer_advance.models.developer_advance import (
    ACTIVE_STATUSES, APPROVED, BOOKED_STATUSES, FULLY_ADJUSTED, IMPORTED, MV_OPENING, MV_OPENING_REVERSAL,
    PARTIALLY_ADJUSTED, PENDING_ACCEPTANCE, POSTED, REJECTED, REVERSED, UNDER_REVIEW, Developer,
    DeveloperAdvanceAdjustment, DeveloperAdvanceBatch, DeveloperAdvanceMovement, DeveloperAdvanceRecord,
    DeveloperRecoveryAllocation,
)
from app.modules.developer_advance.services.common import (
    ZERO, audit, flat_label, money, record_event, society_scope,
)
from app.modules.developer_advance.services.ledger import SRC_OPENING, AdvanceLedger
from app.utils.local_time import society_today


def scoped(user: User, society_id: UUID) -> None:
    """404 (not 403) for another society's data, so ids cannot be probed."""
    if user.society_id is not None and user.society_id != society_id:
        raise HTTPException(404, "Not found")


class BatchService:

    def __init__(self, db: Session):
        self.db = db
        self.ledger = AdvanceLedger(db)

    # ── lookups ───────────────────────────────────────────────────────────────

    def developer(self, society_id: UUID, developer_id: Optional[UUID], name: Optional[str], user: User) -> Developer:
        if developer_id:
            dev = self.db.get(Developer, developer_id)
            if dev is None or dev.society_id != society_id:
                raise HTTPException(404, "Developer not found")
            return dev
        name = " ".join((name or "").split())
        if not name:
            raise HTTPException(422, "Name the developer")
        dev = self.db.query(Developer).filter(Developer.society_id == society_id, func.lower(Developer.name) == name.lower()).first()
        if dev is None:
            dev = Developer(society_id=society_id, name=name)
            self.db.add(dev)
            self.db.flush()
        return dev

    def get_batch(self, batch_id: UUID, user: User, lock: bool = False) -> DeveloperAdvanceBatch:
        q = self.db.query(DeveloperAdvanceBatch).filter(DeveloperAdvanceBatch.id == batch_id)
        if lock:
            q = q.with_for_update()
        batch = q.first()
        if batch is None:
            raise HTTPException(404, "Batch not found")
        scoped(user, batch.society_id)
        return batch

    def get_record(self, record_id: UUID, user: User, lock: bool = False) -> DeveloperAdvanceRecord:
        q = self.db.query(DeveloperAdvanceRecord).filter(DeveloperAdvanceRecord.id == record_id)
        if lock:
            q = q.with_for_update()
        rec = q.first()
        if rec is None:
            raise HTTPException(404, "Advance record not found")
        scoped(user, rec.society_id)
        return rec

    def _next_batch_number(self, society_id: UUID) -> str:
        n = (self.db.query(func.count(DeveloperAdvanceBatch.id)).filter(DeveloperAdvanceBatch.society_id == society_id).scalar() or 0) + 1
        while self.db.query(DeveloperAdvanceBatch.id).filter(
                DeveloperAdvanceBatch.society_id == society_id, DeveloperAdvanceBatch.batch_number == f"DAB-{n:04d}").first():
            n += 1
        return f"DAB-{n:04d}"

    # ── import ────────────────────────────────────────────────────────────────

    def create_batch(self, society_id: UUID, developer: Developer, results: List[dict], user: User, *,
                     title: Optional[str] = None, source_file_name: Optional[str] = None, request=None) -> DeveloperAdvanceBatch:
        """A batch of provisional records from validated rows. Refused if any row has an error: the file is fixed and
        sent again, so a batch never holds half a file."""
        if not results:
            raise HTTPException(422, "There are no rows to import")
        bad = [r for r in results if r["status"] != "ready"]
        if bad:
            raise HTTPException(422, f"{len(bad)} row(s) have errors — fix them and import again (nothing was imported)")
        batch = DeveloperAdvanceBatch(
            society_id=society_id, developer_id=developer.id, batch_number=self._next_batch_number(society_id),
            title=title, status=IMPORTED, source_file_name=source_file_name, created_by=user.id,
            record_count=len(results), total_amount=ZERO)
        self.db.add(batch)
        self.db.flush()
        total = ZERO
        for i, r in enumerate(results, start=1):
            ok = r["_ok"]
            recognised = money(ok["original_amount"]) - money(ok["already_consumed"])
            self.db.add(DeveloperAdvanceRecord(
                society_id=society_id, batch_id=batch.id, developer_id=developer.id, wing_id=ok["wing_id"],
                flat_id=ok["flat_id"], resident_id=ok.get("resident_id"), line_no=i,
                source_record_id=ok.get("source_record_id"), import_key=ok["import_key"],
                original_amount=ok["original_amount"], already_consumed=ok["already_consumed"],
                recognised_amount=recognised, remaining_amount=recognised,
                original_payment_date=ok["original_payment_date"], payment_reference=ok.get("payment_reference"),
                start_period=ok["start_period"], end_period=ok["end_period"],
                supporting_document=ok.get("supporting_document"), notes=ok.get("notes"),
                status=IMPORTED, created_by=user.id))
            total += recognised
        batch.total_amount = total
        record_event(self.db, society_id, "batch", batch.id, "imported", user, None, IMPORTED,
                     f"{len(results)} record(s), ₹{total}")
        audit(self.db, AuditAction.CREATE, "DeveloperAdvanceBatch", batch.id, user, request,
              new_values={"batch": batch.batch_number, "records": len(results), "total": str(total)})
        self.db.flush()
        return batch

    # ── review ────────────────────────────────────────────────────────────────

    def _records(self, batch: DeveloperAdvanceBatch, ids: Optional[Iterable[UUID]] = None) -> List[DeveloperAdvanceRecord]:
        q = self.db.query(DeveloperAdvanceRecord).filter(DeveloperAdvanceRecord.batch_id == batch.id)
        if ids is not None:
            q = q.filter(DeveloperAdvanceRecord.id.in_(list(ids)))
        return q.order_by(DeveloperAdvanceRecord.line_no).all()

    def _editable(self, batch: DeveloperAdvanceBatch) -> None:
        if batch.status not in (IMPORTED, UNDER_REVIEW):
            raise HTTPException(409, f"Batch {batch.batch_number} is {batch.status}: records can no longer be changed")

    def verify(self, batch_id: UUID, user: User, record_ids: Optional[List[UUID]] = None, note: Optional[str] = None,
               request=None) -> DeveloperAdvanceBatch:
        batch = self.get_batch(batch_id, user, lock=True)
        self._editable(batch)
        n = 0
        for rec in self._records(batch, record_ids):
            if rec.status == REJECTED:
                continue
            rec.verification_status, rec.verified_by, rec.verified_at = "verified", user.id, datetime.utcnow()
            if rec.status == IMPORTED:
                rec.status = UNDER_REVIEW
            n += 1
        if n and batch.status == IMPORTED:
            batch.status = UNDER_REVIEW
        record_event(self.db, batch.society_id, "batch", batch.id, "verified", user, None, batch.status, f"{n} record(s). {note or ''}".strip())
        audit(self.db, AuditAction.UPDATE, "DeveloperAdvanceBatch", batch.id, user, request, new_values={"verified": n})
        self.db.flush()
        return batch

    def reject_record(self, record_id: UUID, reason: str, user: User, request=None) -> DeveloperAdvanceRecord:
        rec = self.get_record(record_id, user, lock=True)
        batch = self.get_batch(rec.batch_id, user)
        self._editable(batch)
        if not (reason or "").strip():
            raise HTTPException(422, "Give the reason for rejecting this record")
        old = rec.status
        rec.status, rec.verification_status = REJECTED, "rejected"
        self._refresh_batch_totals(batch)
        record_event(self.db, rec.society_id, "record", rec.id, "rejected", user, old, REJECTED, reason)
        audit(self.db, AuditAction.REJECT, "DeveloperAdvanceRecord", rec.id, user, request, notes=reason)
        self.db.flush()
        return rec

    def update_record(self, record_id: UUID, data: dict, user: User, request=None) -> DeveloperAdvanceRecord:
        """Correct a record before approval (wrong flat, resident, period, amount). The change resets its verification
        and is kept in the history. After posting, use reverse_record and import it again."""
        rec = self.get_record(record_id, user, lock=True)
        batch = self.get_batch(rec.batch_id, user)
        self._editable(batch)
        old = {k: str(getattr(rec, k)) for k in data}
        if "flat_id" in data:
            flat = self.db.query(Flat).filter(Flat.id == data["flat_id"]).first()
            if flat is None or flat.wing.society_id != rec.society_id:
                raise HTTPException(422, "Flat not found in this society")
            rec.flat_id, rec.wing_id = flat.id, flat.wing_id
            if "resident_id" not in data:
                rec.resident_id = None
        if "resident_id" in data:
            self._check_resident(rec.society_id, rec.flat_id, data["resident_id"])
            rec.resident_id = data["resident_id"]
        for f in ("payment_reference", "supporting_document", "notes"):
            if f in data:
                setattr(rec, f, data[f])
        if "original_amount" in data or "already_consumed" in data:
            amount = money(data.get("original_amount", rec.original_amount))
            consumed = money(data.get("already_consumed", rec.already_consumed))
            if amount <= 0 or consumed < 0 or consumed > amount:
                raise HTTPException(422, "Amount must be more than zero and the consumed part cannot exceed it")
            rec.original_amount, rec.already_consumed = amount, consumed
            rec.recognised_amount = rec.remaining_amount = amount - consumed
        if "start_period" in data or "end_period" in data:
            from app.modules.developer_advance.services.common import last_of_month, first_of_month
            s = first_of_month(data.get("start_period", rec.start_period))
            e = last_of_month(data.get("end_period", rec.end_period))
            if e < s:
                raise HTTPException(422, "Invalid advance period: it ends before it starts")
            rec.start_period, rec.end_period = s, e
        from app.modules.developer_advance.services.importing import _import_key
        rec.import_key = _import_key(rec.flat_id, rec.payment_reference, rec.original_payment_date, rec.original_amount,
                                     rec.start_period, rec.end_period)
        clash = self.db.query(DeveloperAdvanceRecord.id).filter(
            DeveloperAdvanceRecord.society_id == rec.society_id, DeveloperAdvanceRecord.import_key == rec.import_key,
            DeveloperAdvanceRecord.id != rec.id).first()
        if clash:
            raise HTTPException(409, "Another record is already exactly like this one")
        rec.verification_status, rec.verified_by, rec.verified_at = "pending", None, None
        if rec.status == UNDER_REVIEW:
            rec.status = IMPORTED
        self._refresh_batch_totals(batch)
        record_event(self.db, rec.society_id, "record", rec.id, "corrected", user, None, rec.status, f"was {old}")
        audit(self.db, AuditAction.UPDATE, "DeveloperAdvanceRecord", rec.id, user, request, old_values=old,
              new_values={k: str(v) for k, v in data.items()})
        self.db.flush()
        return rec

    def _check_resident(self, society_id: UUID, flat_id: UUID, resident_id: Optional[UUID]) -> None:
        if resident_id is None:
            return
        res = self.db.get(Resident, resident_id)
        if res is None or res.flat_id != flat_id or res.flat.wing.society_id != society_id:
            raise HTTPException(422, "That resident is not in this flat")

    def _refresh_batch_totals(self, batch: DeveloperAdvanceBatch) -> None:
        total, count = self.db.query(func.coalesce(func.sum(DeveloperAdvanceRecord.recognised_amount), 0), func.count(DeveloperAdvanceRecord.id)).filter(
            DeveloperAdvanceRecord.batch_id == batch.id, DeveloperAdvanceRecord.status != REJECTED).one()
        batch.total_amount, batch.record_count = money(total), count

    # ── approval workflow ─────────────────────────────────────────────────────

    def submit(self, batch_id: UUID, control_total: Decimal, user: User, note: Optional[str] = None, request=None):
        """Submit for approval. `control_total` is the total of the developer's own statement; it must equal the
        batch's recognised total (totals reconciled), and every live record must be verified."""
        batch = self.get_batch(batch_id, user, lock=True)
        if batch.status not in (IMPORTED, UNDER_REVIEW):
            raise HTTPException(409, f"Batch {batch.batch_number} is {batch.status}")
        live = [r for r in self._records(batch) if r.status != REJECTED]
        if not live:
            raise HTTPException(422, "The batch has no records left")
        unverified = [r for r in live if r.verification_status != "verified"]
        if unverified:
            raise HTTPException(409, f"{len(unverified)} record(s) are not verified yet")
        total = sum((money(r.recognised_amount) for r in live), ZERO)
        if money(control_total) != total:
            raise HTTPException(409, f"Control total ₹{money(control_total)} does not match the batch total ₹{total}")
        old = batch.status
        batch.status = PENDING_ACCEPTANCE
        batch.submitted_by, batch.submitted_at = user.id, datetime.utcnow()
        batch.total_amount, batch.record_count = total, len(live)
        for r in live:
            r.status = PENDING_ACCEPTANCE
        record_event(self.db, batch.society_id, "batch", batch.id, "submitted", user, old, batch.status, note)
        audit(self.db, AuditAction.UPDATE, "DeveloperAdvanceBatch", batch.id, user, request,
              new_values={"status": batch.status, "total": str(total)})
        self.db.flush()
        return batch

    def record_handover_acceptance(self, batch_id: UUID, accepted: bool, reference: Optional[str], user: User, request=None):
        batch = self.get_batch(batch_id, user, lock=True)
        if batch.status in (POSTED, REJECTED, REVERSED):
            raise HTTPException(409, f"Batch {batch.batch_number} is {batch.status}")
        if accepted and not (reference or "").strip():
            raise HTTPException(422, "Give the resolution or letter that records the handover acceptance")
        batch.handover_acceptance = "accepted" if accepted else "pending"
        batch.handover_reference = (reference or "").strip() or None
        record_event(self.db, batch.society_id, "batch", batch.id, "handover_acceptance", user, None, batch.status,
                     f"{batch.handover_acceptance}: {batch.handover_reference or ''}")
        audit(self.db, AuditAction.UPDATE, "DeveloperAdvanceBatch", batch.id, user, request,
              new_values={"handover_acceptance": batch.handover_acceptance, "reference": batch.handover_reference})
        self.db.flush()
        return batch

    def _is_maker(self, batch: DeveloperAdvanceBatch, user: User) -> bool:
        return user.id in (batch.created_by, batch.submitted_by)

    def approve(self, batch_id: UUID, user: User, note: Optional[str] = None, request=None):
        batch = self.get_batch(batch_id, user, lock=True)
        if batch.status != PENDING_ACCEPTANCE:
            raise HTTPException(409, f"Batch {batch.batch_number} is {batch.status}: only a submitted batch can be approved")
        if batch.handover_acceptance != "accepted":
            raise HTTPException(409, "The handover has not been accepted yet: record the acceptance before approving")
        # The preparer cannot approve while someone else who did not prepare or submit it could. When the only other
        # admins also took part in preparing it, nobody independent exists, so the batch must not be left stuck.
        if self._is_maker(batch, user) and self.ledger.accounts.other_approver_exists(
                batch.society_id, user.id, also_excluding=(batch.created_by, batch.submitted_by)):
            raise HTTPException(403, "The person who prepared the batch cannot approve it — another approver is available")
        old = batch.status
        batch.status = APPROVED
        batch.approved_by, batch.approved_at, batch.approval_note = user.id, datetime.utcnow(), note
        for r in self._records(batch):
            if r.status == PENDING_ACCEPTANCE:
                r.status, r.approved_by, r.approved_at = APPROVED, user.id, batch.approved_at
        record_event(self.db, batch.society_id, "batch", batch.id, "approved", user, old, APPROVED, note)
        audit(self.db, AuditAction.APPROVE, "DeveloperAdvanceBatch", batch.id, user, request,
              new_values={"total": str(batch.total_amount)}, notes=note)
        self.db.flush()
        return batch

    def reject(self, batch_id: UUID, reason: str, user: User, request=None):
        batch = self.get_batch(batch_id, user, lock=True)
        if batch.status in (POSTED, REJECTED, REVERSED, APPROVED):
            raise HTTPException(409, f"Batch {batch.batch_number} is {batch.status} and cannot be rejected")
        if not (reason or "").strip():
            raise HTTPException(422, "Give the reason for rejecting the batch")
        old = batch.status
        batch.status, batch.rejected_reason = REJECTED, reason
        for r in self._records(batch):
            r.status = REJECTED
        record_event(self.db, batch.society_id, "batch", batch.id, "rejected", user, old, REJECTED, reason)
        audit(self.db, AuditAction.REJECT, "DeveloperAdvanceBatch", batch.id, user, request, notes=reason)
        self.db.flush()
        return batch

    # ── posting ───────────────────────────────────────────────────────────────

    def _opening_lines(self, batch: DeveloperAdvanceBatch, records: List[DeveloperAdvanceRecord]) -> List[Line]:
        lines: List[Line] = []
        sid = batch.society_id
        for r in records:
            amt = money(r.recognised_amount)
            if amt <= 0:
                continue
            tag = f"{flat_label(r.flat)} — {r.payment_reference or r.source_record_id or r.id}"
            lines.append(self.ledger.rec_line(r.flat, sid, debit=amt, narration=f"Developer advance recoverable {tag}"))
            lines.append(self.ledger.liab_line(r.flat, sid, credit=amt, narration=f"Resident maintenance advance {tag}"))
        return lines

    def preview(self, batch_id: UUID, user: User) -> dict:
        """The accounting the post would make, line by line and consolidated, without writing a voucher."""
        batch = self.get_batch(batch_id, user)
        recs = [r for r in self._records(batch) if r.status not in (REJECTED,)]
        rows, rec_total, liab_total = [], ZERO, ZERO
        for r in recs:
            amt = money(r.recognised_amount)
            rec_total += amt
            liab_total += amt
            rows.append({
                "advance_id": str(r.id), "flat": flat_label(r.flat), "resident": r.resident.full_name if r.resident else None,
                "debit_account": "Developer – Maintenance Advance Recoverable", "credit_account": "Resident – Maintenance Advance Liability",
                "amount": str(amt)})
        by_flat = {}
        for row in rows:
            by_flat[row["flat"]] = money(by_flat.get(row["flat"], ZERO)) + money(row["amount"])
        return {
            "batch_id": str(batch.id), "batch_number": batch.batch_number, "status": batch.status,
            "can_post": batch.status == APPROVED, "lines": rows,
            "consolidated": [
                {"account": "Developer – Maintenance Advance Recoverable", "debit": str(rec_total), "credit": "0.00"},
                {"account": "Resident – Maintenance Advance Liability", "debit": "0.00", "credit": str(liab_total)}],
            "flat_totals": [{"flat": k, "amount": str(v)} for k, v in sorted(by_flat.items())],
            "total_debit": str(rec_total), "total_credit": str(liab_total),
            "bank_or_cash_receipt": False,
            "note": "No bank or cash entry is made: this recognises the society's claim on the developer and the matching "
                    "credit owed to residents.",
        }

    def post(self, batch_id: UUID, user: User, posting_date: Optional[date] = None, request=None) -> DeveloperAdvanceBatch:
        batch = self.get_batch(batch_id, user, lock=True)
        if batch.status == POSTED or batch.opening_voucher_id:
            raise HTTPException(409, f"Batch {batch.batch_number} is already posted")
        if batch.status != APPROVED:
            raise HTTPException(409, f"Batch {batch.batch_number} is {batch.status}: it must be approved before it is posted")
        if batch.handover_acceptance != "accepted":
            raise HTTPException(409, "The handover has not been accepted")
        records = [r for r in self._records(batch) if r.status == APPROVED]
        if not records:
            raise HTTPException(422, "There is nothing to post")
        on = posting_date or batch.posting_date or society_today(self.db, batch.society_id)
        today = society_today(self.db, batch.society_id)
        if on > today:
            raise HTTPException(422, "The posting date cannot be in the future")
        lines = self._opening_lines(batch, records)
        # One voucher for the whole batch. build_voucher refuses a closed year and unbalanced lines; any exception leaves
        # the session to be rolled back by the caller, so there is never a half-posted batch.
        voucher = self.ledger.post(
            batch.society_id, "journal", on, lines,
            narration=f"Opening developer maintenance advance — batch {batch.batch_number} ({len(records)} flat advance(s))",
            reference=batch.batch_number, source_type=SRC_OPENING, source_id=batch.id, user=user)
        now = datetime.utcnow()
        for r in records:
            amt = money(r.recognised_amount)
            r.status, r.posted_at, r.opening_voucher_id = POSTED, now, voucher.id
            self.ledger.move(r, voucher, MV_OPENING, liability=amt, recoverable=amt, source_type=SRC_OPENING,
                             source_id=batch.id, reference=r.payment_reference, user=user)
        batch.status, batch.posted_by, batch.posted_at = POSTED, user.id, now
        batch.posting_date, batch.opening_voucher_id = voucher.voucher_date, voucher.id
        record_event(self.db, batch.society_id, "batch", batch.id, "posted", user, APPROVED, POSTED, voucher.voucher_number)
        audit(self.db, AuditAction.CREATE, "Voucher", voucher.id, user, request,
              new_values={"voucher": voucher.voucher_number, "batch": batch.batch_number, "amount": str(voucher.amount)})
        self.db.flush()
        return batch

    # ── corrections after posting ─────────────────────────────────────────────

    def reverse_record(self, record_id: UUID, reason: str, user: User, request=None) -> DeveloperAdvanceRecord:
        """Take one posted advance out of the books with a reversal voucher (wrong flat, wrong period, duplicate). Not
        possible while bills are still settled from it or recoveries are allocated to it: reverse those first."""
        rec = self.get_record(record_id, user, lock=True)
        if not (reason or "").strip():
            raise HTTPException(422, "Give the reason for the reversal")
        if rec.status not in BOOKED_STATUSES:
            raise HTTPException(409, f"This advance is {rec.status}: only a posted advance can be reversed")
        live_adj = self.db.query(func.count(DeveloperAdvanceAdjustment.id)).filter(
            DeveloperAdvanceAdjustment.advance_id == rec.id, DeveloperAdvanceAdjustment.reversed_at.is_(None)).scalar()
        if live_adj:
            raise HTTPException(409, f"{live_adj} bill adjustment(s) use this advance: reverse them first")
        live_alloc = self.db.query(func.count(DeveloperRecoveryAllocation.id)).filter(
            DeveloperRecoveryAllocation.advance_id == rec.id, DeveloperRecoveryAllocation.reversed_at.is_(None)).scalar()
        if live_alloc:
            raise HTTPException(409, "Recoveries are allocated to this advance: reverse those allocations first")
        original = self.db.get(Voucher, rec.opening_voucher_id)
        amt = money(rec.recognised_amount)
        lines = [self.ledger.rec_line(rec.flat, rec.society_id, credit=amt, narration=f"Reversal: developer advance {flat_label(rec.flat)}"),
                 self.ledger.liab_line(rec.flat, rec.society_id, debit=amt, narration=f"Reversal: resident advance {flat_label(rec.flat)}")]
        rev = self.ledger.reverse_lines(original, lines, f"{flat_label(rec.flat)} — {reason}", user)
        self.ledger.move(rec, rev, MV_OPENING_REVERSAL, liability=-amt, recoverable=-amt, source_type=SRC_OPENING,
                         source_id=rec.batch_id, reference=rec.payment_reference, user=user)
        old = rec.status
        rec.status, rec.reversed_at, rec.reversal_reason, rec.reversal_voucher_id = REVERSED, datetime.utcnow(), reason, rev.id
        rec.remaining_amount = ZERO
        record_event(self.db, rec.society_id, "record", rec.id, "reversed", user, old, REVERSED, reason)
        audit(self.db, AuditAction.UPDATE, "DeveloperAdvanceRecord", rec.id, user, request, notes=reason,
              new_values={"reversal_voucher": rev.voucher_number})
        self.db.flush()
        return rec

    def reassign_resident(self, record_id: UUID, resident_id: Optional[UUID], reason: str, user: User, request=None):
        """Name who the advance now belongs to (an ownership or occupancy change). The flat — the sub-ledger — does not
        change, so no voucher is needed; the change is recorded, and the record is released for automatic adjustment."""
        rec = self.get_record(record_id, user, lock=True)
        if not (reason or "").strip():
            raise HTTPException(422, "Give the reason (for example the transfer or the new owner)")
        self._check_resident(rec.society_id, rec.flat_id, resident_id)
        old = str(rec.resident_id)
        rec.resident_id, rec.needs_owner_review = resident_id, False
        record_event(self.db, rec.society_id, "record", rec.id, "resident_changed", user, None, rec.status, f"{old} → {resident_id}: {reason}")
        audit(self.db, AuditAction.UPDATE, "DeveloperAdvanceRecord", rec.id, user, request,
              old_values={"resident_id": old}, new_values={"resident_id": str(resident_id)}, notes=reason)
        self.db.flush()
        return rec
