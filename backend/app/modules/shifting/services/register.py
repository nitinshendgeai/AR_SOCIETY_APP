"""The shifting register: flat-wise, ledger-wise and date-wise, in the shape every other register uses (columns, rows,
totals), so the same PDF, Excel and CSV writers print it. Totals count receipts that stand; the check against the two
ledgers says where the books differ and why."""
from datetime import date
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.models.flat import Flat
from app.models.society import Society
from app.modules.accounts.models.accounts import Account, Voucher, VoucherEntry
from app.modules.accounts.services.more_registers import _amt, _col, _fmt_date, _words
from app.modules.billing.services.bill_pdf import MODE_LABEL
from app.modules.billing.models.billing import MaintenanceBill, PaymentMode
from app.modules.shifting.models.shifting import (
    COLLECTED_ON_BILL, INWARD, LINKED, OUTWARD, SHIFTING_TYPES, TYPE_LABELS, ShiftingBillReview, ShiftingPayment,
    ShiftingRequest, ShiftingSettings,
)
from app.modules.shifting.services.billed import CANCELLED, PAID, PART_PAID, BilledChargeService
from app.modules.shifting.services.payments import posting_status, voucher_of
from app.modules.shifting.services.requests import flat_label

ZERO = Decimal("0")
VIEWS = ("date", "flat", "ledger")
STATUS_LABELS = {
    "awaiting_approval": "Awaiting approval", "awaiting_collection": "Not collected", "on_bill": "On maintenance bill",
    "collected": "Collected", "pending_verification": "Collected, pending verification",
    "posting_rejected": "Collected, posting rejected", "not_posted": "Collected, pending posting",
    "receipt_cancelled": "Receipt cancelled", "collected_on_bill": "Collected on maintenance bill",
    "bill_no_longer_paid": "Closed on a bill no longer paid", "rejected": "Request rejected", "withdrawn": "Withdrawn",
}
_LIVE = ("collected", "pending_verification", "posting_rejected", "not_posted")
_BY_POSTING = {"posted": "collected", "pending_verification": "pending_verification", "rejected": "posting_rejected"}


class ShiftingRegister:
    def __init__(self, db: Session):
        self.db = db
        self.billed = BilledChargeService(db)

    def _entries(self, society_id: UUID) -> list:
        """One entry per receipt, and one for a request that has no standing receipt."""
        requests = (self.db.query(ShiftingRequest)
                    .options(joinedload(ShiftingRequest.flat).joinedload(Flat.wing), joinedload(ShiftingRequest.payments))
                    .filter(ShiftingRequest.society_id == society_id).all())
        links = {r.request_id: r for r in self.db.query(ShiftingBillReview).filter(
            ShiftingBillReview.society_id == society_id, ShiftingBillReview.decision == LINKED)}
        out = []
        for req in requests:
            for p in req.payments:
                status = ("receipt_cancelled" if p.cancelled_at
                          else _BY_POSTING.get(posting_status(p, voucher_of(self.db, p.id)), "not_posted"))
                out.append((req, p, status, ""))
            if req.live_payment is None:
                out.append((req, None, *self._without_receipt(req, links.get(req.id))))
        return out

    def _without_receipt(self, req, link) -> tuple:
        bill = self.db.get(MaintenanceBill, link.line.bill_id) if link is not None and link.line else None
        state = self.billed.bill_state(bill) if bill is not None else None
        number = bill.invoice_number if bill is not None else ""
        if req.status == COLLECTED_ON_BILL:
            still = state == PAID or (state == PART_PAID and link.charge_paid)
            return ("collected_on_bill" if still else "bill_no_longer_paid"), number
        if req.status == "submitted":
            return "awaiting_approval", ""
        if req.status == "approved":
            return ("on_bill", number) if state not in (None, CANCELLED) else ("awaiting_collection", "")
        return req.status, ""

    def register(self, society_id: UUID, *, view: str = "date", date_from: Optional[date] = None,
                 date_to: Optional[date] = None, wing_id: Optional[UUID] = None, flat_id: Optional[UUID] = None,
                 owner: Optional[str] = None, tenant: Optional[str] = None, shifting_type: Optional[str] = None,
                 ledger_id: Optional[UUID] = None, receipt_number: Optional[str] = None,
                 status: Optional[str] = None) -> dict:
        settings = self.db.query(ShiftingSettings).filter(ShiftingSettings.society_id == society_id).first()
        ledgers = {} if settings is None else {
            INWARD: self.db.get(Account, settings.inward_ledger_id),
            OUTWARD: self.db.get(Account, settings.outward_ledger_id)}
        society = self.db.get(Society, society_id)
        picked = []
        for req, pay, state, bill_no in self._entries(society_id):
            # a receipt is dated the day the money came; a request without one, the day it was asked
            when = pay.payment_date if pay else req.created_at.date()
            ledger = ledgers.get(req.shifting_type)
            if ((date_from and when < date_from) or (date_to and when > date_to)
                    or (wing_id and req.flat.wing_id != wing_id) or (flat_id and req.flat_id != flat_id)
                    or (owner and owner.strip().lower() not in req.owner_name.lower())
                    or (tenant and tenant.strip().lower() not in req.tenant_name.lower())
                    or (shifting_type and req.shifting_type != shifting_type)
                    or (ledger_id and (ledger is None or ledger.id != ledger_id))
                    or (receipt_number and (not pay or receipt_number.strip().lower() not in pay.receipt_number.lower()))
                    or (status and state != status)):
                continue
            picked.append((when, req, pay, state, bill_no, ledger))

        group_of = {"date": lambda e: "", "flat": lambda e: flat_label(e[1].flat),
                    "ledger": lambda e: e[5].name if e[5] else TYPE_LABELS[e[1].shifting_type]}[view]
        picked.sort(key=lambda e: (group_of(e), e[0], e[1].request_number, e[2].receipt_number if e[2] else ""))

        rows, sums, counts = [], {INWARD: ZERO, OUTWARD: ZERO}, {INWARD: 0, OUTWARD: 0}
        waiting = ZERO
        group, subtotal = None, ZERO
        for entry in picked:
            when, req, pay, state, bill_no, ledger = entry
            if view != "date" and group is not None and group_of(entry) != group:
                rows.append(self._subtotal(group, subtotal))
                subtotal = ZERO
            group = group_of(entry)
            if state in _LIVE:
                sums[req.shifting_type] += pay.amount
                counts[req.shifting_type] += 1
                subtotal += pay.amount
                if state != "collected":
                    waiting += pay.amount
            rows.append({
                "request_no": req.request_number, "request_date": _fmt_date(req.created_at.date()),
                "shifting_date": _fmt_date(req.expected_date), "society": society.name if society else "",
                "wing": req.flat.wing.name, "flat_no": req.flat.flat_number, "owner": req.owner_name,
                "tenant": req.tenant_name, "type": _words(req.shifting_type), "ledger": ledger.name if ledger else "",
                "amount": _amt(pay.amount if pay else req.amount),
                "receipt_no": pay.receipt_number if pay else "", "receipt_date": _fmt_date(pay.payment_date) if pay else "",
                "mode": MODE_LABEL.get(PaymentMode(pay.mode), pay.mode) if pay else "",
                "reference": (pay.transaction_ref or "") if pay else "", "bill_no": bill_no,
                "status": STATUS_LABELS[state]})
        if view != "date" and group is not None:
            rows.append(self._subtotal(group, subtotal))

        totals = [
            {"label": "Inward receipts", "value": str(counts[INWARD])},
            {"label": "Inward Rs.", "value": _amt(sums[INWARD])},
            {"label": "Outward receipts", "value": str(counts[OUTWARD])},
            {"label": "Outward Rs.", "value": _amt(sums[OUTWARD])},
            {"label": "Collected Rs.", "value": _amt(sums[INWARD] + sums[OUTWARD])},
        ]
        if waiting:
            totals.append({"label": "Of which not yet posted Rs.", "value": _amt(waiting)})
        checks = []
        # The ledgers can be checked only against everything collected: not against one flat's or one person's share.
        if not any((wing_id, flat_id, owner, tenant, receipt_number, status)):
            for kind in SHIFTING_TYPES:
                ledger = ledgers.get(kind)
                if ledger is None or (shifting_type and kind != shifting_type) or (ledger_id and ledger.id != ledger_id):
                    continue
                books, ours = self._ledger_movement(ledger.id, date_from, date_to)
                checks.append({"ledger": ledger.name, "register": _amt(sums[kind]), "books": _amt(books),
                               "from_receipts": _amt(ours), "other_entries": _amt(books - ours),
                               "difference": _amt(sums[kind] - books)})
                totals.append({"label": f"{ledger.name} ledger Rs.", "value": _amt(books)})
                if books != sums[kind]:
                    totals.append({"label": f"{ledger.name}: register less ledger Rs.", "value": _amt(sums[kind] - books)})
                if books != ours:
                    totals.append({"label": f"{ledger.name}: other entries in the ledger Rs.", "value": _amt(books - ours)})

        span = " to ".join(_fmt_date(d) for d in (date_from, date_to) if d)
        label = {"date": "Date-wise", "flat": "Flat-wise", "ledger": "Ledger-wise"}[view]
        return {
            "kind": "shifting", "title": "Shifting Charges Register",
            "subtitle": f"{label}{' · ' + span if span else ''}",
            "columns": [
                _col("request_no", "Request No.", 24), _col("request_date", "Requested", 17),
                _col("shifting_date", "Shifting", 17), _col("society", "Society", 0), _col("wing", "Wing", 12, phone=True),
                _col("flat_no", "Flat No.", 12, phone=True), _col("owner", "Owner", 0, phone=True),
                _col("tenant", "Tenant", 0), _col("type", "Type", 15), _col("ledger", "Ledger", 0),
                _col("amount", "Amount Rs.", 20, True, True), _col("receipt_no", "Receipt No.", 27),
                _col("receipt_date", "Receipt Date", 17), _col("mode", "Mode", 14), _col("reference", "Reference", 22),
                _col("bill_no", "Bill No.", 20), _col("status", "Status", 26, phone=True)],
            "phone_head": "owner", "rows": rows, "totals": totals, "checks": checks,
            "statuses": [{"value": None, "label": "All"}] + [{"value": v, "label": l} for v, l in STATUS_LABELS.items()],
            "uses_period": True, "uses_month": False,
        }

    @staticmethod
    def _subtotal(group: str, amount: Decimal) -> dict:
        return {"request_no": f"Collected: {group}", "amount": _amt(amount), "is_total": True}

    def _ledger_movement(self, account_id: UUID, date_from, date_to) -> tuple:
        """(net credit of the ledger, the part of it that came from shifting receipts): approved, standing vouchers, the
        year-end closing left out. A reversal of a closed year's receipt counts as the receipts'."""
        q = (self.db.query(Voucher.source_type, Voucher.reversal_of_id,
                           func.coalesce(func.sum(VoucherEntry.credit - VoucherEntry.debit), 0))
             .join(VoucherEntry, VoucherEntry.voucher_id == Voucher.id)
             .filter(VoucherEntry.account_id == account_id, Voucher.is_cancelled == False,     # noqa: E712
                     Voucher.approval_status == "approved", Voucher.voucher_type != "closing"))
        if date_from:
            q = q.filter(Voucher.voucher_date >= date_from)
        if date_to:
            q = q.filter(Voucher.voucher_date <= date_to)
        books = ours = ZERO
        for source_type, reversal_of, amount in q.group_by(Voucher.source_type, Voucher.reversal_of_id).all():
            amount = Decimal(str(amount))
            books += amount
            if source_type == "shifting_payment" or (reversal_of is not None and self.db.query(Voucher.id).filter(
                    Voucher.id == reversal_of, Voucher.source_type == "shifting_payment").first()):
                ours += amount
        return books, ours

    def billed_history(self, society_id: UUID) -> dict:
        """Shifting charges that were raised on maintenance bills. Read only, and not part of the shifting totals: that
        money is in the ledgers the bills posted to."""
        links = {r.line_item_id: r for r in self.db.query(ShiftingBillReview).filter(
            ShiftingBillReview.society_id == society_id, ShiftingBillReview.decision == LINKED)}
        rows, total = [], ZERO
        for li, bill in self.billed.lines_for(society_id):
            link = links.get(li.id)
            linked_to = self.db.get(ShiftingRequest, link.request_id).request_number if link else ""
            total += li.total
            rows.append({"bill_no": bill.invoice_number, "bill_date": _fmt_date(bill.bill_date),
                         "flat": flat_label(bill.flat), "description": li.description, "amount": _amt(li.total),
                         "bill_state": _words(self.billed.bill_state(bill)), "request_no": linked_to})
        return {
            "kind": "shifting_billed", "title": "Shifting Charges on Maintenance Bills",
            "subtitle": "Raised on bills; not included in the shifting register totals",
            "columns": [_col("bill_no", "Bill No.", 28, phone=True), _col("bill_date", "Bill Date", 20),
                        _col("flat", "Flat", 24, phone=True), _col("description", "Description", 0, phone=True),
                        _col("amount", "Amount Rs.", 24, True, True), _col("bill_state", "Bill", 24),
                        _col("request_no", "Linked Request", 30)],
            "phone_head": "flat", "rows": rows,
            "totals": [{"label": "Lines", "value": str(len(rows))}, {"label": "Amount Rs.", "value": _amt(total)}],
            "statuses": [], "uses_period": False, "uses_month": False,
        }
