"""Duplicate entries: finding them, marking them, and reversing them.

Four kinds of entry are checked: payments received (Billing), accounting vouchers, vendor bills and vendor payments.

- Payments, vendor bills and vendor payments are compared here. Vouchers use what the Accounts Agent already found
  (its R-DUP rules), so the two never disagree.
- A group of entries is "confirmed" when the evidence is strong (the same reference, the same bill number, the same
  source posted twice) and "possible" when only the amount and date match. Nothing is ever reversed automatically.
- An administrator can add their own word: mark an entry as a duplicate, or say it is not (it then stops being
  flagged). That is `DuplicateMark`.
- Reversing is done by the module that owns the entry, with a reason, and keeps the original on the books; this
  service only chooses which one to call and refuses what must be undone elsewhere (a voucher posted from a bill or
  payment follows that bill or payment; a payment already matched to a bank statement row is unmatched first).
  The rights check (Society Admin and Platform Admin) is on the routes."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.tenant_scope import assert_society_access
from app.models.audit_log import AuditAction
from app.models.user import User
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts_agent.models.agent import AgentFinding
from app.modules.billing.models.billing import (
    BankStatementEntry, BankStatementMatchStatus, OnlinePaymentSubmission, ReconciliationStatus,
)
from app.modules.duplicates.models.duplicates import ENTITY_TYPES, KIND_DUPLICATE, KIND_NOT_DUPLICATE, DuplicateMark
from app.modules.vendor.models.vendor import VendorInvoice, VendorPaymentTransaction
from app.services.audit_service import AuditService

CONFIRMED, POSSIBLE, MARKED = "confirmed", "possible", "marked"
# What a row says in a register or an export.
DUPLICATE_WORDS = {CONFIRMED: "Duplicate", POSSIBLE: "Possible duplicate", MARKED: "Marked duplicate"}
_STRENGTH = {MARKED: 3, CONFIRMED: 2, POSSIBLE: 1}
MODELS = {"payment": OnlinePaymentSubmission, "voucher": Voucher,
          "vendor_invoice": VendorInvoice, "vendor_payment": VendorPaymentTransaction}
# A finding the agent has closed (resolved or dismissed) is no longer a duplicate to look at.
_CLOSED_FINDINGS = ("RESOLVED", "DISMISSED", "IGNORED", "FALSE_POSITIVE")


def _ref(v) -> str:
    return (v or "").strip().lower()


class DuplicatesService:
    def __init__(self, db: Session):
        self.db = db

    # ── Entries, as the screen shows them ────────────────────────────────────

    def _payment_entry(self, p: OnlinePaymentSubmission) -> dict:
        flat = p.flat
        return {"type": "payment", "id": str(p.id), "number": p.receipt_number, "date": p.payment_date.isoformat(),
                "amount": str(p.amount), "reference": p.transaction_ref,
                "label": f"Receipt {p.receipt_number}" + (f" · Flat {flat.flat_number}" if flat else ""),
                "detail": f"{getattr(p.payment_mode, 'value', p.payment_mode)}"}

    @staticmethod
    def _voucher_entry(v: Voucher) -> dict:
        return {"type": "voucher", "id": str(v.id), "number": v.voucher_number, "date": v.voucher_date.isoformat(),
                "amount": str(v.amount), "reference": v.reference,
                "label": f"Voucher {v.voucher_number}", "detail": (v.narration or "")[:120]}

    @staticmethod
    def _invoice_entry(i: VendorInvoice) -> dict:
        return {"type": "vendor_invoice", "id": str(i.id), "number": i.invoice_number,
                "date": i.invoice_date.isoformat(), "amount": str(i.total_amount), "reference": i.invoice_number,
                "label": f"Bill {i.invoice_number}" + (f" · {i.vendor.company_name}" if i.vendor else ""), "detail": ""}

    @staticmethod
    def _vpayment_entry(p: VendorPaymentTransaction) -> dict:
        return {"type": "vendor_payment", "id": str(p.id), "number": p.payment_number,
                "date": p.payment_date.isoformat(), "amount": str(p.amount), "reference": p.transaction_ref,
                "label": f"Payment {p.payment_number}", "detail": ""}

    # ── Detection ────────────────────────────────────────────────────────────

    def _payment_groups(self, society_id: UUID) -> list:
        rows = (self.db.query(OnlinePaymentSubmission)
                .filter(OnlinePaymentSubmission.society_id == society_id,
                        OnlinePaymentSubmission.status != ReconciliationStatus.REJECTED).all())
        by_ref, by_day = defaultdict(list), defaultdict(list)
        for p in rows:
            r = _ref(p.transaction_ref)
            if r:
                by_ref[(p.flat_id, Decimal(p.amount), r)].append(p)
            by_day[(p.flat_id, Decimal(p.amount), p.payment_date)].append(p)
        out, seen = [], set()
        for key, members in by_ref.items():
            if len(members) > 1:
                seen.add(frozenset(m.id for m in members))
                out.append((CONFIRMED, f"Same flat, amount and reference ({members[0].transaction_ref}).",
                            [self._payment_entry(m) for m in members]))
        for key, members in by_day.items():
            ids = frozenset(m.id for m in members)
            if len(members) > 1 and ids not in seen:
                refs = {_ref(m.transaction_ref) for m in members}
                strong = len(refs) == 1 and "" not in refs
                out.append((CONFIRMED if strong else POSSIBLE,
                            "Same flat, amount and date" + (" and reference." if strong else
                                                           "; the reference differs or is missing."),
                            [self._payment_entry(m) for m in members]))
        return out

    def _voucher_groups(self, society_id: UUID) -> list:
        findings = (self.db.query(AgentFinding)
                    .filter(AgentFinding.society_id == society_id, AgentFinding.category == "duplicate",
                            AgentFinding.status.notin_(_CLOSED_FINDINGS), AgentFinding.voucher_id.isnot(None)).all())
        out = []
        for f in findings:
            other_id = (f.evidence or {}).get("other_voucher_id")
            ids = [f.voucher_id] + ([UUID(other_id)] if other_id else [])
            vouchers = [v for v in self.db.query(Voucher).filter(Voucher.id.in_(ids)).all()
                        if not v.is_cancelled and v.reversed_at is None and v.reversal_of_id is None]
            if len(vouchers) > 1:
                out.append((CONFIRMED if f.finding_class == "CONFIRMED" else POSSIBLE, f.title + ". " + f.explanation,
                            [self._voucher_entry(v) for v in vouchers]))
        return out

    def _vendor_groups(self, society_id: UUID) -> list:
        out = []
        invoices = (self.db.query(VendorInvoice)
                    .filter(VendorInvoice.society_id == society_id, VendorInvoice.is_active == True).all())  # noqa: E712
        by_no, by_day = defaultdict(list), defaultdict(list)
        for i in invoices:
            by_no[(i.vendor_id, _ref(i.invoice_number), Decimal(i.total_amount))].append(i)
            by_day[(i.vendor_id, Decimal(i.total_amount), i.invoice_date)].append(i)
        seen = set()
        for members in by_no.values():
            if len(members) > 1:
                seen.add(frozenset(m.id for m in members))
                out.append((CONFIRMED, f"Same vendor, bill number ({members[0].invoice_number}) and amount.",
                            [self._invoice_entry(m) for m in members]))
        for members in by_day.values():
            if len(members) > 1 and frozenset(m.id for m in members) not in seen:
                out.append((POSSIBLE, "Same vendor, amount and date; the bill numbers differ.",
                            [self._invoice_entry(m) for m in members]))
        payments = (self.db.query(VendorPaymentTransaction)
                    .filter(VendorPaymentTransaction.society_id == society_id,
                            VendorPaymentTransaction.is_reversed == False).all())  # noqa: E712
        pay_ref, pay_day = defaultdict(list), defaultdict(list)
        for p in payments:
            if _ref(p.transaction_ref):
                pay_ref[(p.vendor_id, Decimal(p.amount), _ref(p.transaction_ref))].append(p)
            pay_day[(p.vendor_id, Decimal(p.amount), p.payment_date)].append(p)
        seen = set()
        for members in pay_ref.values():
            if len(members) > 1:
                seen.add(frozenset(m.id for m in members))
                out.append((CONFIRMED, f"Same vendor, amount and reference ({members[0].transaction_ref}).",
                            [self._vpayment_entry(m) for m in members]))
        for members in pay_day.values():
            if len(members) > 1 and frozenset(m.id for m in members) not in seen:
                out.append((POSSIBLE, "Same vendor, amount and date; the reference differs or is missing.",
                            [self._vpayment_entry(m) for m in members]))
        return out

    def _marks(self, society_id: UUID) -> list:
        return self.db.query(DuplicateMark).filter(DuplicateMark.society_id == society_id).all()

    def _live_entry(self, entity_type: str, entity_id: UUID) -> Optional[dict]:
        """The marked entry as the screen shows it, or None when it is gone or already reversed."""
        e = self.db.query(MODELS[entity_type]).filter(MODELS[entity_type].id == entity_id).first()
        if e is None:
            return None
        if entity_type == "payment":
            return None if e.status == ReconciliationStatus.REJECTED else self._payment_entry(e)
        if entity_type == "voucher":
            return None if (e.is_cancelled or e.reversed_at) else self._voucher_entry(e)
        if entity_type == "vendor_invoice":
            return self._invoice_entry(e) if e.is_active else None
        return None if e.is_reversed else self._vpayment_entry(e)

    def groups(self, society_id: UUID) -> list:
        """Every group of likely duplicates, strongest first. A group is a list of 2 or more live entries."""
        marks = self._marks(society_id)
        cleared = {(m.entity_type, str(m.entity_id)) for m in marks if m.kind == KIND_NOT_DUPLICATE}
        out = []
        for build in (self._payment_groups, self._voucher_groups, self._vendor_groups):
            for level, why, entries in build(society_id):
                entries = [e for e in entries if (e["type"], e["id"]) not in cleared]
                if len(entries) > 1:
                    out.append({"level": level, "why": why, "entries": entries})
        for m in marks:
            if m.kind != KIND_DUPLICATE:
                continue
            entry = self._live_entry(m.entity_type, m.entity_id)
            if entry is None:
                continue
            entries = [entry]
            if m.duplicate_of_id:
                other = self._live_entry(m.entity_type, m.duplicate_of_id)
                if other is not None:
                    entries.append(other)
            out.append({"level": MARKED, "why": "Marked as a duplicate by an administrator"
                                                + (f": {m.reason}" if m.reason else "."), "entries": entries})
        out.sort(key=lambda g: -_STRENGTH[g["level"]])
        for i, g in enumerate(out):
            g["key"] = f"g{i}"
        return out

    def flags(self, society_id: UUID) -> dict:
        """{entry type: {entry id: level}} for highlighting rows in the registers and reports. An entry in several groups
        shows the strongest."""
        flags = {t: {} for t in ENTITY_TYPES}
        for g in self.groups(society_id):
            for e in g["entries"]:
                have = flags[e["type"]].get(e["id"])
                if have is None or _STRENGTH[g["level"]] > _STRENGTH[have]:
                    flags[e["type"]][e["id"]] = g["level"]
        return flags

    # ── An administrator's own word ──────────────────────────────────────────

    def _entity(self, society_id: UUID, entity_type: str, entity_id: UUID):
        if entity_type not in MODELS:
            raise HTTPException(422, "Unknown entry type")
        e = self.db.query(MODELS[entity_type]).filter(MODELS[entity_type].id == entity_id).first()
        if e is None or e.society_id != society_id:
            raise HTTPException(404, "Entry not found")
        return e

    def _audit(self, user: User, action: str, entity_type: str, entity_id, request=None, **values) -> None:
        AuditService.log(db=self.db, action=AuditAction.UPDATE, module="duplicates", entity_id=str(entity_id),
                         entity_type=entity_type, user=user, request=request,
                         new_values={"action": action, **values})

    def set_mark(self, society_id: UUID, kind: str, entity_type: str, entity_id: UUID, reason: Optional[str],
                 duplicate_of_id: Optional[UUID], user: User, request=None) -> DuplicateMark:
        self._entity(society_id, entity_type, entity_id)
        if duplicate_of_id is not None:
            self._entity(society_id, entity_type, duplicate_of_id)
            if duplicate_of_id == entity_id:
                raise HTTPException(422, "An entry cannot be a duplicate of itself")
        mark = (self.db.query(DuplicateMark)
                .filter(DuplicateMark.society_id == society_id, DuplicateMark.entity_type == entity_type,
                        DuplicateMark.entity_id == entity_id).first())
        if mark is None:
            mark = DuplicateMark(society_id=society_id, entity_type=entity_type, entity_id=entity_id)
            self.db.add(mark)
        mark.kind, mark.reason, mark.duplicate_of_id, mark.marked_by = kind, reason, duplicate_of_id, user.id
        self._audit(user, "mark_duplicate" if kind == KIND_DUPLICATE else "mark_not_duplicate",
                    entity_type, entity_id, request, reason=reason)
        self.db.commit()
        self.db.refresh(mark)
        return mark

    def clear_mark(self, society_id: UUID, entity_type: str, entity_id: UUID, user: User, request=None) -> None:
        mark = (self.db.query(DuplicateMark)
                .filter(DuplicateMark.society_id == society_id, DuplicateMark.entity_type == entity_type,
                        DuplicateMark.entity_id == entity_id).first())
        if mark is None:
            raise HTTPException(404, "No mark on this entry")
        self.db.delete(mark)
        self._audit(user, "clear_mark", entity_type, entity_id, request)
        self.db.commit()

    # ── Reversal ─────────────────────────────────────────────────────────────

    def reverse(self, society_id: UUID, entity_type: str, entity_id: UUID, reason: str, user: User, request=None) -> dict:
        """Reverse one entry with a reason. The original stays on the books, marked reversed, and balances go back."""
        entity = self._entity(society_id, entity_type, entity_id)
        assert_society_access(user, entity.society_id)
        if entity_type == "payment":
            self._reverse_payment(entity, reason, user)
        elif entity_type == "voucher":
            self._reverse_voucher(entity, reason, user, request)
        elif entity_type == "vendor_payment":
            from app.modules.vendor.services.vendor_service import VendorService_
            VendorService_(self.db).reverse_vendor_payment(entity.id, reason, user)
        else:
            from app.modules.vendor.services.vendor_service import VendorService_
            VendorService_(self.db).cancel_invoice(entity.id, reason, user, reverse_payments=False)
        self._audit(user, "reverse_duplicate", entity_type, entity_id, request, reason=reason)
        self.db.commit()
        return {"type": entity_type, "id": str(entity_id), "reversed": True}

    def _reverse_payment(self, p: OnlinePaymentSubmission, reason: str, user: User) -> None:
        if p.status == ReconciliationStatus.REJECTED:
            raise HTTPException(409, "This payment is already reversed")
        matched = (self.db.query(BankStatementEntry)
                   .filter(BankStatementEntry.matched_submission_id == p.id,
                           BankStatementEntry.match_status == BankStatementMatchStatus.MATCHED).first())
        if matched is not None:
            raise HTTPException(409, "This payment is matched to a bank statement row. Unmatch it in the bank "
                                     "reconciliation first, then reverse it here.")
        from app.modules.billing.services.billing_service import BillingService
        BillingService(self.db).update_online_payment_status(
            p.id, ReconciliationStatus.REJECTED, f"Reversed as a duplicate: {reason}", user)

    def _reverse_voucher(self, v: Voucher, reason: str, user: User, request) -> None:
        from app.modules.accounts.services.accounts_service import AccountsService
        svc = AccountsService(self.db)
        voucher = svc.get_voucher(v.id)
        svc._assert_manual(voucher, "reverse")      # a bill's or payment's own voucher follows that bill or payment
        svc.void(voucher, reason, user)             # cancelled, or mirrored in the open year when its year is closed
        self.db.flush()
