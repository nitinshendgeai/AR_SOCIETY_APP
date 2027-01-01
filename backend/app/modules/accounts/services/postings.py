"""
Automatic postings — the vouchers the society's books get from the rest of
the app, so maintenance billing, receipts and vendor bills never have to be
entered twice:

  Maintenance bill issued   Member Bill   Dr Members' Dues (flat)
                                          Cr Service Charges / recoveries / Sinking
                                             Fund / Repairs Fund / Interest on Arrears…
                                             (by the bill line's charge head), GST Payable
  Bill cancelled            its Member Bill voucher is cancelled
  Payment received          Receipt       Dr Cash in Hand (cash) or the default bank
                                          Cr Members' Dues (flat)
  Payment bounced/rejected  its Receipt voucher is cancelled
  Vendor bill entered       Purchase      Dr the expense head (the bill's own, else
                                             by vendor category)
                                          Cr Sundry Creditors (vendor)
  Vendor paid               Payment       Dr Sundry Creditors (vendor)
                                          Cr Cash in Hand (cash) or the default bank

Hooks never fail the billing or vendor action they follow: a posting that
can't be made is logged, and "Sync postings" (sync_society) catches up
whatever is missing — which is also how books opened after bills and
payments already exist get them.
"""
import calendar
import logging
from datetime import date
from decimal import Decimal
from typing import List, Dict, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, func, not_, select
from sqlalchemy.orm import Session

from app.models.user import User
from app.modules.accounts.models.accounts import Account, Voucher
from app.modules.accounts.services.accounts_service import (
    ZERO, AccountsService, Line, fiscal_year, live_posting, money,
)
from app.modules.vendor.services.work_orders import inr
from app.modules.accounts.services.chart_of_accounts import VENDOR_CATEGORY_LEDGER, bill_line_ledger_key
from app.modules.billing.models.billing import (
    BillStatus, ChargeType, MaintenanceBill, MaintenanceChargeConfig, MaintenanceElement, OnlinePaymentSubmission,
    PaymentMode, PaymentReceipt, ReconciliationStatus,
)
from app.modules.billing.services.bill_pdf import MODE_LABEL, _bill_month, flat_label, member


def _member_of_name(req) -> str:
    """'Wing A 101 (Rahul Nair)' from a shifting request: the owner as recorded when it was made."""
    return f"{flat_label(req.flat)} ({req.owner_name})"


def _member_of(flat, resident=None) -> str:
    """'Wing A 101 (Rahul Nair)', or just the flat when no member is on record."""
    m = member(flat, resident) if flat else None
    return f"{flat_label(flat)} ({m.full_name})" if m else flat_label(flat)
from app.modules.billing.services.receipt_pdf import payment_detail
from app.modules.accounts.services.posting_errors import AccountingPostingErrorService
from app.modules.shifting.models.shifting import TYPE_LABELS, ShiftingPayment, ShiftingSettings
from app.modules.vendor.models.vendor import VendorInvoice, VendorPaymentTransaction

logger = logging.getLogger(__name__)

POSTED_BILL_STATUSES = (BillStatus.ISSUED, BillStatus.PARTIALLY_PAID, BillStatus.PAID, BillStatus.OVERDUE)


# Share-capital hooks: hook name → the source_type of the voucher it makes.
SHARE_HOOK_SOURCES = {"post_share_issue": "share_issue", "post_share_refund": "share_refund"}


# Payroll hooks: hook name → the source_type of the voucher it makes.
PAYROLL_HOOK_SOURCES = {"post_payroll_run": "payroll_run", "post_payroll_payment": "payroll_payment",
                        "post_staff_advance": "staff_advance", "post_staff_advance_waiver": "staff_advance_waiver"}
# Fixed-deposit hooks (see post_fd*): hook name → the source_type of the voucher it makes.
FD_HOOK_SOURCES = {"post_fd": "fd_principal", "cancel_fd": "fd_principal", "post_fd_interest": "fd_interest",
                   "cancel_fd_interest": "fd_interest", "post_fd_close": "fd_close"}


class AccountPostings:

    def __init__(self, db: Session, accounts: Optional[AccountsService] = None):
        self.db = db
        self.accounts = accounts or AccountsService(db)
        self._element_codes: Dict[UUID, Dict[str, str]] = {}
        # What sync_society tried to post and could not, with the reason, for the person who pressed "Post now"
        self.failures: List[dict] = []

    # ── helpers ───────────────────────────────────────────────────────────────

    def active_voucher(self, source_type: str, source_id: UUID) -> Optional[Voucher]:
        return self.db.query(Voucher).filter(
            Voucher.source_type == source_type, Voucher.source_id == source_id, live_posting()).first()

    def _cancel_source(self, source_type: str, source_id: UUID, reason: str, user: Optional[User]) -> bool:
        """Cancel the posting of a cancelled bill or payment — or, if its
        year's books are closed, reverse it in the open year."""
        voucher = self.active_voucher(source_type, source_id)
        if voucher:
            self.accounts.void(voucher, reason, user)
            return True
        return False

    def _post(self, society_id: UUID, voucher_type: str, d: date, lines, *, narration: str, **kw) -> Voucher:
        """Post on the document's own date — or, if that year's books are
        closed, on the first day of the next open year."""
        on = self.accounts.open_posting_date(society_id, d)
        if on != d:
            narration = f"{narration} (dated {d:%d %b %Y}; FY {fiscal_year(d)} books closed)"
        return self.accounts.build_voucher(society_id, voucher_type, on, lines, narration=narration, **kw)

    def _element_info(self, society_id: UUID) -> dict:
        """Charge head name → (element code, the ledger the element is set to credit or None)."""
        if society_id not in self._element_codes:
            rows = (self.db.query(MaintenanceChargeConfig.name, MaintenanceElement.code, MaintenanceElement.credit_ledger_id)
                    .join(MaintenanceElement, MaintenanceElement.id == MaintenanceChargeConfig.element_id)
                    .filter(MaintenanceChargeConfig.society_id == society_id).all())
            self._element_codes[society_id] = {name: (code, ledger) for name, code, ledger in rows}
        return self._element_codes[society_id]

    def _element_code(self, society_id: UUID, description: str) -> Optional[str]:
        return (self._element_info(society_id).get(description) or (None, None))[0]

    def _configured_ledger_id(self, society_id: UUID, li) -> Optional[UUID]:
        """The ledger the society set for this line's element, whether or not it is still usable. Interest and
        non-occupancy lines always follow their fixed rule and have none."""
        desc = (li.description or "").lower()
        if li.charge_type == ChargeType.PENALTY or "non-occupancy" in desc or "non occupancy" in desc:
            return None
        return (self._element_info(society_id).get(li.description) or (None, None))[1]

    def _configured_ledger(self, society_id: UUID, li) -> Optional[Account]:
        """The usable ledger the society set for this line's element, if any. This is for looking up only: posting a
        bill goes through `bill_ledger_problems` first, so a ledger that was chosen and is now closed stops the posting
        and never falls back to the standard ledger."""
        ledger_id = self._configured_ledger_id(society_id, li)
        if ledger_id is None:
            return None
        acc = self.db.get(Account, ledger_id)
        return acc if acc is not None and acc.society_id == society_id and acc.is_active else None

    def bill_ledger_problems(self, bill: MaintenanceBill) -> List[str]:
        """Why this bill cannot be posted to the books right now: a line whose chosen ledger (the one fixed on the line
        when the bill was made, else the one its element is set to) has been closed or is missing. The posting never
        substitutes another ledger for it, so the answer is to reopen the ledger or regenerate the bill."""
        sid, problems = bill.society_id, []
        for li in bill.line_items:
            saved = li.credit_ledger_id is not None
            ledger_id = li.credit_ledger_id if saved else self._configured_ledger_id(sid, li)
            if ledger_id is None:
                continue
            acc = self.db.get(Account, ledger_id)
            where = "saved on this line when the bill was made" if saved else "set for its charge head"
            if acc is None or acc.society_id != sid:
                problems.append(f"{li.description}: the ledger {where} is missing. Choose a ledger for the charge and "
                                f"regenerate the cycle's bills.")
            elif not acc.is_active:
                problems.append(f"{li.description}: the ledger {where} ('{acc.name}') is closed. Reopen it in the Chart "
                                f"of Accounts, or choose another ledger and regenerate the cycle's bills.")
        return list(dict.fromkeys(problems))

    def stored_ledger(self, society_id: UUID, li) -> Optional[Account]:
        """The ledger fixed on the line when its bill was made (see billing/services/credit_ledger.py)."""
        if li.credit_ledger_id is None:
            return None
        acc = self.db.get(Account, li.credit_ledger_id)
        return acc if acc is not None and acc.society_id == society_id else None

    def _cash_or_bank(self, society_id: UUID, is_cash: bool) -> Account:
        if is_cash:
            return self.accounts.system_account(society_id, "cash")
        return self.accounts.default_bank(society_id)

    def run(self, hook: str, *args) -> None:
        """Run a posting hook inside a savepoint, never failing the caller's
        action: if the posting can't be made, only it is rolled back."""
        try:
            with self.db.begin_nested():
                getattr(self, hook)(*args)
            obj = args[0] if args else None
            if obj is not None and getattr(obj, "id", None) and getattr(obj, "society_id", None):
                source_type = {
                    "post_bill": "maintenance_bill", "cancel_bill": "maintenance_bill",
                    "post_receipt": "payment_receipt", "online_payment_status_changed": "online_payment",
                    "post_online_payment": "online_payment", "post_vendor_invoice": "vendor_invoice",
                    "post_vendor_payment": "vendor_payment", "reverse_vendor_payment": "vendor_payment",
                    "post_advance_allocation": "advance_allocation",
                    **SHARE_HOOK_SOURCES,
                    **PAYROLL_HOOK_SOURCES,
                    **FD_HOOK_SOURCES,
                }.get(hook, hook)
                AccountingPostingErrorService(self.db).resolve(
                    obj.society_id, source_type, obj.id, hook,
                    getattr(args[-1], "id", None) if args and isinstance(args[-1], User) else None
                )
        except Exception as exc:  # noqa: BLE001 — operational action must not fail
            self.accounts._charts.clear()
            self._element_codes.clear()
            obj = args[0] if args else None
            if obj is not None and getattr(obj, "id", None) and getattr(obj, "society_id", None):
                source_type = {
                    "post_bill": "maintenance_bill",
                    "post_receipt": "payment_receipt",
                    "post_online_payment": "online_payment",
                    "post_vendor_invoice": "vendor_invoice",
                    "post_vendor_payment": "vendor_payment",
                    "reverse_vendor_payment": "vendor_payment",
                    "post_advance_allocation": "advance_allocation",
                    **SHARE_HOOK_SOURCES,
                    **PAYROLL_HOOK_SOURCES,
                    **FD_HOOK_SOURCES,
                }.get(hook, hook)
                try:
                    AccountingPostingErrorService(self.db).record(obj.society_id, source_type, obj.id, hook, exc)
                except Exception:
                    logger.exception("[accounts] could not persist posting exception for %s", hook)
            logger.exception("[accounts] automatic posting %s failed", hook)

    # ── Maintenance bills ─────────────────────────────────────────────────────

    def post_bill(self, bill: MaintenanceBill, user: Optional[User] = None) -> Optional[Voucher]:
        if self.active_voucher("maintenance_bill", bill.id):
            return None
        closed = self.bill_ledger_problems(bill)
        if closed:
            raise HTTPException(422, f"Bill {bill.invoice_number} is not posted to the books - " + " ".join(closed))
        sid = bill.society_id
        dues = self.accounts.system_account(sid, "members_dues")
        credits: Dict[str, Decimal] = {}
        configured: Dict[str, Account] = {}
        for li in bill.line_items:
            acc = self.stored_ledger(sid, li) or self._configured_ledger(sid, li)
            if acc is not None:
                key = f"acc:{acc.id}"
                configured[key] = acc
            else:
                key = bill_line_ledger_key(li, self._element_code(sid, li.description))
            credits[key] = credits.get(key, ZERO) + money(li.amount)
            if money(li.tax_amount):
                credits["gst_payable"] = credits.get("gst_payable", ZERO) + money(li.tax_amount)
        if money(bill.penalty_amount):
            credits["interest_on_arrears"] = credits.get("interest_on_arrears", ZERO) + money(bill.penalty_amount)
        total = money(bill.total_amount) + money(bill.penalty_amount)
        if total <= 0:
            return None
        diff = total - sum(credits.values(), ZERO)
        if diff:
            credits["round_off"] = credits.get("round_off", ZERO) + diff

        flat = bill.flat
        lines = [Line(dues, debit=total, flat_id=bill.flat_id)]
        for key, amount in credits.items():
            acc = configured.get(key) or self.accounts.system_account(sid, key)
            if amount > 0:
                lines.append(Line(acc, credit=amount))
            elif amount < 0:
                lines.append(Line(acc, debit=-amount))
        return self._post(
            sid, "bill", bill.bill_date, lines, user=user,
            narration=f"{_bill_month(bill)} — {_member_of(flat, bill.resident)}",
            reference=bill.invoice_number, source_type="maintenance_bill", source_id=bill.id)

    def cancel_bill(self, bill: MaintenanceBill, user: Optional[User] = None) -> None:
        self._cancel_source("maintenance_bill", bill.id,
                            f"Bill {bill.invoice_number} cancelled: {bill.cancellation_reason or ''}".strip(), user)

    # ── Payments from members ─────────────────────────────────────────────────

    def _post_member_receipt(self, source_type: str, p, user: Optional[User]) -> Optional[Voucher]:
        if self.active_voucher(source_type, p.id) or money(p.amount) <= 0:
            return None
        sid = p.society_id
        flat = p.flat or (p.bill.flat if p.bill else None)
        flat_id = p.flat_id or (p.bill.flat_id if p.bill else None)
        chosen = getattr(p, "deposit_account", None) if getattr(p, "deposit_account_id", None) else None
        cash_bank = chosen or self._cash_or_bank(sid, p.payment_mode == PaymentMode.CASH)
        dues = self.accounts.system_account(sid, "members_dues")
        advance_control = self.accounts.system_account(sid, "advance_maintenance")
        against = f" against Bill {p.bill.invoice_number}" if p.bill else " on account"

        # PaymentReceipt is always on-bill. OnlinePaymentSubmission can leave
        # an unapplied balance, which is a member credit/advance rather than
        # a negative AR balance. Keep both amounts in the receipt voucher so
        # the GL and the member subledgers reconcile.
        applied = money(p.amount)
        unapplied_amount = ZERO
        if source_type == "online_payment":
            from app.modules.billing.services.allocations import allocated
            applied = min(money(p.amount), allocated(p))
            unapplied_amount = money(p.amount) - applied

        lines = [Line(cash_bank, debit=money(p.amount))]
        if applied > 0:
            from app.modules.accounts.services.entities import AccountingEntityService
            ar = AccountingEntityService(self.db).ensure_flat_member(flat, dues)
            lines.append(Line(dues, credit=applied, flat_id=flat_id, entity_account_id=ar.id))
        if unapplied_amount > 0:
            from app.modules.accounts.services.entities import AccountingEntityService
            advance = AccountingEntityService(self.db).ensure_flat_advance(flat, advance_control)
            lines.append(Line(advance_control, credit=unapplied_amount, flat_id=flat_id,
                              entity_account_id=advance.id))

        narration = (f"Received from {_member_of(flat, p.bill.resident if p.bill else None)} "
                     f"vide {payment_detail(p)}{against}")
        return self._post(
            sid, "receipt", p.payment_date, lines,
            narration=narration, reference=p.receipt_number,
            source_type=source_type, source_id=p.id, user=user)

    def post_advance_allocation(self, allocation, user: Optional[User] = None) -> Optional[Voucher]:
        """Move an already-recorded member advance onto a maintenance demand.

        This is only used when a previously unapplied payment is later set
        off. The original receipt remains the cash receipt; this voucher is
        the appropriation from the member advance liability to member AR.
        """
        if self.active_voucher("advance_allocation", allocation.id) or money(allocation.amount) <= 0:
            return None
        payment = allocation.payment
        bill = allocation.bill
        if not payment or not bill:
            return None
        flat = payment.flat or bill.flat
        dues = self.accounts.system_account(payment.society_id, "members_dues")
        advance_control = self.accounts.system_account(payment.society_id, "advance_maintenance")
        from app.modules.accounts.services.entities import AccountingEntityService
        entities = AccountingEntityService(self.db)
        ar = entities.ensure_flat_member(flat, dues)
        advance = entities.ensure_flat_advance(flat, advance_control)
        return self._post(
            payment.society_id, "journal", bill.bill_date,
            [Line(advance_control, debit=money(allocation.amount), flat_id=flat.id, entity_account_id=advance.id),
             Line(dues, credit=money(allocation.amount), flat_id=flat.id, entity_account_id=ar.id)],
            narration=f"Advance applied to Bill {bill.invoice_number} — {flat.flat_number}",
            reference=payment.receipt_number,
            source_type="advance_allocation", source_id=allocation.id, user=user)

    def post_receipt(self, receipt: PaymentReceipt, user: Optional[User] = None) -> Optional[Voucher]:
        if receipt.is_reversed:
            return None
        return self._post_member_receipt("payment_receipt", receipt, user)

    def post_online_payment(self, sub: OnlinePaymentSubmission, user: Optional[User] = None) -> Optional[Voucher]:
        if sub.status == ReconciliationStatus.REJECTED or not sub.is_active:
            return None
        return self._post_member_receipt("online_payment", sub, user)

    def online_payment_status_changed(self, sub: OnlinePaymentSubmission, user: Optional[User] = None) -> None:
        if sub.status == ReconciliationStatus.REJECTED:
            self._cancel_source("online_payment", sub.id,
                                f"Payment {sub.receipt_number} rejected: {sub.review_notes or ''}".strip(), user)
        else:
            self.post_online_payment(sub, user)

    # ── Shifting charges ──────────────────────────────────────────────────────

    def post_shifting_payment(self, payment: ShiftingPayment, user: Optional[User] = None) -> Voucher:
        """Dr cash / bank, Cr the inward or outward shifting ledger. No flat tag: this is the society's income, not a
        member's dues. One collected by an accounts-entry person waits for the Committee Treasurer."""
        standing = self._standing_shifting_voucher(payment.id)
        if standing:
            return standing
        sid, req = payment.society_id, payment.request
        settings = self.db.query(ShiftingSettings).filter(ShiftingSettings.society_id == sid).first()
        income = self.db.get(Account, settings.inward_ledger_id if req.shifting_type == "inward"
                             else settings.outward_ledger_id)
        collector = self.db.get(User, payment.received_by) if payment.received_by else user
        pending = self.accounts.is_entry_only(collector)
        mode = PaymentMode(payment.mode)
        detail = MODE_LABEL.get(mode, payment.mode) + (f" {payment.transaction_ref}" if payment.transaction_ref else "")
        narration = (f"{TYPE_LABELS[req.shifting_type]} charge received from {_member_of_name(req)} vide {detail}, "
                     f"request {req.request_number}")
        return self._post(
            sid, "receipt", payment.payment_date,
            [Line(payment.cash_bank, debit=money(payment.amount)), Line(income, credit=money(payment.amount))],
            narration=narration, reference=payment.receipt_number, source_type="shifting_payment",
            source_id=payment.id, user=collector, approval_status="pending" if pending else "approved")

    def _standing_shifting_voucher(self, payment_id: UUID) -> Optional[Voucher]:
        """A voucher not cancelled or reversed, approved or still waiting: `active_voucher` sees approved ones only."""
        return self.db.query(Voucher).filter(
            Voucher.source_type == "shifting_payment", Voucher.source_id == payment_id,
            Voucher.is_cancelled == False, Voucher.reversed_at.is_(None)).first()      # noqa: E712

    def _shifting_unsettled(self, society_id: UUID) -> tuple:
        """(live payments with no voucher, cancelled ones whose voucher still stands)."""
        standing = select(Voucher.source_id).where(
            Voucher.society_id == society_id, Voucher.source_type == "shifting_payment",
            Voucher.is_cancelled == False, Voucher.reversed_at.is_(None))              # noqa: E712
        q = self.db.query(ShiftingPayment).filter(ShiftingPayment.society_id == society_id)
        return (q.filter(ShiftingPayment.cancelled_at.is_(None), ShiftingPayment.id.not_in(standing)).all(),
                q.filter(ShiftingPayment.cancelled_at.is_not(None), ShiftingPayment.id.in_(standing)).all())

    # ── Amenity deposits ──────────────────────────────────────────────────────

    def post_amenity_deposit(self, booking, cash_bank: Account, paid_on: date, reference: Optional[str],
                             user: Optional[User]) -> Voucher:
        """The refundable deposit taken for a booking: Dr cash / bank, Cr Amenity Deposits Held. It is a liability — the
        society owes it back — not income."""
        if self.active_voucher("amenity_deposit", booking.id):
            raise ValueError("The deposit for this booking is already in the books")
        sid, amount = booking.society_id, money(booking.deposit_amount)
        if amount <= 0:
            raise ValueError("This booking has no deposit")
        held = self.accounts.system_account(sid, "amenity_deposits")
        what = f"{booking.amenity.name if booking.amenity else 'Amenity'} on {booking.booking_date:%d %b %Y}"
        return self._post(
            sid, "receipt", paid_on, [Line(cash_bank, debit=amount), Line(held, credit=amount)],
            narration=f"Deposit received for {what}", reference=reference,
            source_type="amenity_deposit", source_id=booking.id, user=user)

    def post_amenity_deposit_refund(self, booking, retained, cash_bank: Account, paid_on: date,
                                    reference: Optional[str], user: Optional[User]) -> Voucher:
        """The deposit given back: Dr Amenity Deposits Held for the whole deposit, Cr cash / bank for what goes back and
        Cr Amenities Income for what is kept (damage, a late cancellation). All kept makes it a journal."""
        if not self.active_voucher("amenity_deposit", booking.id):
            raise ValueError("The deposit for this booking is not in the books")
        if self.active_voucher("amenity_deposit_refund", booking.id):
            raise ValueError("The deposit for this booking has already been settled")
        sid, deposit, kept = booking.society_id, money(booking.deposit_amount), money(retained)
        if kept < 0 or kept > deposit:
            raise ValueError("The amount kept must be between nothing and the deposit")
        held = self.accounts.system_account(sid, "amenity_deposits")
        lines = [Line(held, debit=deposit)]
        if deposit - kept > 0:
            lines.append(Line(cash_bank, credit=deposit - kept))
        if kept > 0:
            lines.append(Line(self.accounts.system_account(sid, "amenities_income"), credit=kept))
        what = f"{booking.amenity.name if booking.amenity else 'Amenity'} on {booking.booking_date:%d %b %Y}"
        narration = f"Deposit for {what} " + (f"refunded, {inr(kept)} kept" if kept > 0 else "refunded")
        return self._post(
            sid, "payment" if deposit - kept > 0 else "journal", paid_on, lines, narration=narration,
            reference=reference, source_type="amenity_deposit_refund", source_id=booking.id, user=user)

    # ── Vendor bills ──────────────────────────────────────────────────────────

    def _expense_account(self, inv: VendorInvoice) -> Account:
        sid = inv.society_id
        if inv.expense_account_id:
            account = self.db.query(Account).filter(Account.id == inv.expense_account_id).first()
            if account and account.society_id == sid:
                return account
        category = inv.vendor.category.value if inv.vendor and inv.vendor.category else "other"
        return self.accounts.system_account(sid, VENDOR_CATEGORY_LEDGER.get(category, "repairs_general"))

    def post_vendor_invoice(self, inv: VendorInvoice, user: Optional[User] = None) -> Optional[Voucher]:
        if self.active_voucher("vendor_invoice", inv.id) or money(inv.total_amount) <= 0:
            return None
        sid = inv.society_id
        taxable = money(inv.amount)
        cgst = money(inv.cgst_amount)
        sgst = money(inv.sgst_amount)
        igst = money(inv.igst_amount)
        gst = money(inv.gst_amount)
        tds = money(inv.tds_amount)
        gross = money(inv.total_amount)

        # Backward-compatible legacy invoices: gst_amount may exist without
        # component columns. Their migration populates the split; this fallback
        # keeps catch-up posting safe for any older row created before that.
        if gst and not money(cgst + sgst + igst):
            if inv.gst_component == "IGST":
                igst = gst
            else:
                cgst = money(gst / 2)
                sgst = gst - cgst
        input_gst = money(cgst + sgst + igst)
        if gst > 0 and input_gst != gst:
            raise ValueError("Vendor invoice GST component total must equal GST amount")
        if gst > 0 and inv.gst_component == "NONE":
            raise ValueError("GST component is required for a new taxable vendor invoice")
        if money(taxable + gst) != gross:
            raise ValueError("Vendor invoice accounting total must equal taxable amount plus GST")
        if tds < 0 or tds > gross:
            raise ValueError("Invalid TDS amount on vendor invoice")

        creditors = self.accounts.system_account(sid, "sundry_creditors")
        vendor = inv.vendor.company_name if inv.vendor else "vendor"
        expense_amount = taxable if inv.gst_itc_eligible else gross
        lines = [Line(self._expense_account(inv), debit=expense_amount)]
        if inv.gst_itc_eligible:
            if cgst > 0:
                lines.append(Line(self.accounts.system_account(sid, "gst_input_cgst"), debit=cgst))
            if sgst > 0:
                lines.append(Line(self.accounts.system_account(sid, "gst_input_sgst"), debit=sgst))
            if igst > 0:
                lines.append(Line(self.accounts.system_account(sid, "gst_input_igst"), debit=igst))
        if tds > 0:
            lines.append(Line(self.accounts.system_account(sid, "tds_payable"), credit=tds))
        lines.append(Line(creditors, credit=money(gross - tds), vendor_id=inv.vendor_id))
        return self._post(
            sid, "purchase", inv.invoice_date, lines,
            narration=f"Bill {inv.invoice_number} of {vendor}" + (f" — {inv.description}" if inv.description else ""),
            reference=inv.invoice_number, source_type="vendor_invoice", source_id=inv.id, user=user)

    def post_vendor_payment(self, payment: VendorPaymentTransaction,
                            user: Optional[User] = None) -> Optional[Voucher]:
        if payment.is_reversed or self.active_voucher("vendor_payment", payment.id):
            return None
        inv = payment.invoice
        if not inv or money(payment.amount) <= 0:
            return None
        sid = payment.society_id
        creditors = self.accounts.system_account(sid, "sundry_creditors")
        vendor = payment.vendor.company_name if payment.vendor else "vendor"
        from app.modules.accounts.services.entities import AccountingEntityService
        ap = AccountingEntityService(self.db).ensure_vendor(payment.vendor, creditors)
        is_cash = payment.payment_mode.value == "cash"
        detail = payment.payment_mode.value.replace("_", " ").upper()
        if payment.transaction_ref:
            detail += f" {payment.transaction_ref}"
        # The bill is settled in full (Dr creditors); the vendor gets it less the TDS we hold back, and the TDS is owed
        # to the government (Cr TDS payable) until it is deposited.
        tds = money(payment.tds_amount)
        if tds < 0 or tds >= money(payment.amount):
            raise ValueError("Invalid TDS amount on vendor payment")
        lines = [Line(creditors, debit=money(payment.amount),
                      vendor_id=payment.vendor_id, entity_account_id=ap.id),
                 Line(payment.bank_account if payment.bank_account_id else self._cash_or_bank(sid, is_cash),
                      credit=money(payment.amount) - tds)]
        if tds > 0:
            lines.append(Line(self.accounts.system_account(sid, "tds_payable"), credit=tds))
            detail += f", TDS {tds} ({payment.tds_section})"
        return self._post(
            sid, "payment", payment.payment_date, lines,
            narration=f"Paid {vendor} against bill {inv.invoice_number} — {detail}",
            reference=payment.payment_number,
            source_type="vendor_payment", source_id=payment.id, user=user)

    def reverse_vendor_payment(self, payment: VendorPaymentTransaction, reason: str,
                               user: Optional[User] = None) -> None:
        self._cancel_source("vendor_payment", payment.id,
                            f"Vendor payment {payment.payment_number} reversed: {reason}", user)

    def _posted_vendor_payments(self, inv_id: UUID) -> Decimal:
        return money(self.db.query(func.coalesce(func.sum(Voucher.amount), 0))
                     .join(VendorPaymentTransaction, VendorPaymentTransaction.id == Voucher.source_id)
                     .filter(Voucher.source_type == "vendor_payment",
                             VendorPaymentTransaction.invoice_id == inv_id,
                             live_posting()).scalar())

    # ── Share capital (design: docs/audit/ACCOUNTS_AGENT_AUTOPOSTING_DESIGN.md §3.2) ────────────────────────────

    def post_share_issue(self, cert, mode: str = "bank", user: Optional[User] = None) -> Optional[Voucher]:
        """Share money received when a certificate is issued: Dr bank (or cash), Cr Share Capital. A transfer to a new holder
        posts nothing (the capital is unchanged), and neither does a replacement certificate the caller marks as such."""
        amount = money(cert.share_count) * money(cert.face_value)
        if amount <= 0 or self.active_voucher("share_issue", cert.id):
            return None
        sid = cert.society_id
        lines = [Line(self.accounts.resolve_cash_bank(sid, mode == "cash"), debit=amount),
                 Line(self.accounts.system_account(sid, "share_capital"), credit=amount)]
        return self._post(sid, "receipt", min(cert.issue_date, date.today()), lines,
                          narration=f"Share money — certificate {cert.certificate_number}, {cert.holder_name} "
                                    f"({cert.share_count} × {money(cert.face_value)})",
                          reference=cert.certificate_number, source_type="share_issue", source_id=cert.id, user=user)

    def post_share_refund(self, cert, mode: str = "bank", user: Optional[User] = None) -> Optional[Voucher]:
        """Share money paid back when a certificate is surrendered and refunded: Dr Share Capital, Cr bank (or cash)."""
        amount = money(cert.share_count) * money(cert.face_value)
        if amount <= 0 or self.active_voucher("share_refund", cert.id):
            return None
        sid = cert.society_id
        lines = [Line(self.accounts.system_account(sid, "share_capital"), debit=amount),
                 Line(self.accounts.resolve_cash_bank(sid, mode == "cash"), credit=amount)]
        return self._post(sid, "payment", min(cert.ended_on or date.today(), date.today()), lines,
                          narration=f"Share money refunded — certificate {cert.certificate_number}, {cert.holder_name}",
                          reference=cert.certificate_number, source_type="share_refund", source_id=cert.id, user=user)

    # ── Payroll (design: docs/audit/ACCOUNTS_AGENT_AUTOPOSTING_DESIGN.md §3.1) ──────────────────────────────────

    def post_payroll_run(self, run, user: Optional[User] = None) -> Optional[Voucher]:
        """A finalised run books the month's cost and what is owed: Dr Salaries & Wages (gross) and the employer's PF/ESI;
        Cr Salary Payable (net pay), PF Payable, ESI Payable, TDS Payable, Advances to staff (recovered) and other deductions."""
        if self.active_voucher("payroll_run", run.id) or not run.payslips:
            return None
        sid = run.society_id
        ps = run.payslips

        def total(attr):
            return sum((money(getattr(p, attr)) for p in ps), ZERO)

        gross, employer = total("gross"), total("pf_employer") + total("esi_employer")
        credits = [("salary_payable", total("net")), ("pf_payable", total("pf_employee") + total("pf_employer")),
                   ("esi_payable", total("esi_employee") + total("esi_employer")), ("tds_payable", total("tds")),
                   ("advances", total("advance_recovery")), ("staff_deductions_payable", total("other_deduction"))]
        lines = [Line(self.accounts.system_account(sid, "salaries"), debit=gross)]
        if employer > 0:
            lines.append(Line(self.accounts.system_account(sid, "staff_statutory"), debit=employer))
        for key, amount in credits:
            if amount > 0:
                lines.append(Line(self.accounts.system_account(sid, key), credit=amount))
        diff = sum((l.debit for l in lines), ZERO) - sum((l.credit for l in lines), ZERO)
        if diff:                                   # pence of rounding between the slips' columns
            lines.append(Line(self.accounts.system_account(sid, "round_off"), credit=diff) if diff > 0
                         else Line(self.accounts.system_account(sid, "round_off"), debit=-diff))
        last = date(run.year, run.month, calendar.monthrange(run.year, run.month)[1])
        return self._post(sid, "journal", min(last, date.today()), lines,
                          narration=f"Salaries for {last:%B %Y} — {len(ps)} staff",
                          reference=f"PAYROLL-{run.year}-{run.month:02d}", source_type="payroll_run", source_id=run.id, user=user)

    def post_payroll_payment(self, run, payslips, mode: str, paid_on: date, reference: Optional[str],
                             user: Optional[User] = None) -> Optional[Voucher]:
        """Net pay handed over: Dr Salary Payable, Cr cash or bank. One voucher per batch of payslips paid together."""
        import uuid
        amount = sum((money(p.net) for p in payslips), ZERO)
        if amount <= 0:
            return None
        # Vouchers posted before the agent could check their source carry a uuid5 of the batch as `source_id`; they stay as
        # they are and still guard against a second posting. New ones carry the smallest payslip id of the batch, a real
        # row the Accounts Agent can look up (a payslip is paid once, so two batches never share it).
        legacy_id = uuid.uuid5(uuid.NAMESPACE_OID, "payroll-payment:" + ",".join(sorted(str(p.id) for p in payslips)))
        source_id = min((p.id for p in payslips), key=str)
        if self.active_voucher("payroll_payment", legacy_id) or self.active_voucher("payroll_payment", source_id):
            return None
        sid = run.society_id
        lines = [Line(self.accounts.system_account(sid, "salary_payable"), debit=amount),
                 Line(self.accounts.resolve_cash_bank(sid, mode == "cash"), credit=amount)]
        detail = mode.replace("_", " ").upper() + (f" {reference}" if reference else "")
        return self._post(sid, "payment", min(paid_on, date.today()), lines,
                          narration=f"Salary for {run.month:02d}/{run.year} paid to {len(payslips)} staff — {detail}",
                          reference=reference or f"PAYROLL-{run.year}-{run.month:02d}", source_type="payroll_payment",
                          source_id=source_id, user=user)

    def post_staff_advance(self, adv, user: Optional[User] = None) -> Optional[Voucher]:
        """An advance given to a staff member: Dr Advances to Vendors & Staff, Cr bank. Later recoveries credit it."""
        if money(adv.amount) <= 0 or self.active_voucher("staff_advance", adv.id):
            return None
        sid = adv.society_id
        lines = [Line(self.accounts.system_account(sid, "advances"), debit=money(adv.amount)),
                 Line(self.accounts.default_bank(sid), credit=money(adv.amount))]
        return self._post(sid, "payment", min(adv.given_on, date.today()), lines,
                          narration=f"Advance to staff" + (f" — {adv.reason}" if adv.reason else ""),
                          source_type="staff_advance", source_id=adv.id, user=user)

    def post_staff_advance_waiver(self, adv, user: Optional[User] = None) -> Optional[Voucher]:
        """The unrecovered part of an advance is written off: Dr Salaries & Wages, Cr Advances to staff."""
        left = money(adv.amount) - money(adv.recovered)
        if left <= 0 or self.active_voucher("staff_advance_waiver", adv.id):
            return None
        sid = adv.society_id
        lines = [Line(self.accounts.system_account(sid, "salaries"), debit=left),
                 Line(self.accounts.system_account(sid, "advances"), credit=left)]
        return self._post(sid, "journal", min(adv.closed_on or date.today(), date.today()), lines,
                          narration=f"Staff advance waived — {adv.close_note or 'no note'}",
                          source_type="staff_advance_waiver", source_id=adv.id, user=user)

    # ── Fixed deposits (design: docs/audit/ACCOUNTS_AGENT_AUTOPOSTING_DESIGN.md §3.3) ─────────────────────────────

    def _fd_ledger(self, fd) -> Account:
        """The ledger this deposit sits in: its own ledger when the register links one, else Fixed Deposits with Banks."""
        acc = self.db.get(Account, fd.account_id) if fd.account_id else None
        if acc is not None and acc.society_id == fd.society_id and acc.is_active:
            return acc
        return self.accounts.system_account(fd.society_id, "fixed_deposits")

    @staticmethod
    def _not_future(d: date) -> date:
        return min(d, date.today())

    def post_fd(self, fd, user: Optional[User] = None) -> Optional[Voucher]:
        """Money placed in a deposit: Dr the FD ledger, Cr the bank. Called again after an edit, it replaces the entry if the
        amount, date or ledger changed and does nothing otherwise."""
        if fd.status == "cancelled" or money(fd.principal) <= 0:
            return None
        sid = fd.society_id
        ledger = self._fd_ledger(fd)
        on = self._not_future(fd.start_date)
        existing = self.active_voucher("fd_principal", fd.id)
        if existing is not None:
            same = (money(existing.amount) == money(fd.principal) and existing.voucher_date == on
                    and any(e.account_id == ledger.id and money(e.debit) for e in existing.entries))
            if same:
                return None
            self.accounts.void(existing, f"FD {fd.fd_number} changed", user)
        amount = money(fd.principal)
        lines = [Line(ledger, debit=amount), Line(self.accounts.default_bank(sid), credit=amount)]
        return self._post(sid, "payment", on, lines,
                          narration=f"Fixed deposit {fd.fd_number} placed with {fd.bank_name}"
                                    + (f" — {fd.purpose}" if fd.purpose else ""),
                          reference=fd.fd_number, source_type="fd_principal", source_id=fd.id, user=user)

    def cancel_fd(self, fd, reason: str, user: Optional[User] = None) -> None:
        self._cancel_source("fd_principal", fd.id, f"FD {fd.fd_number} cancelled: {reason}", user)

    def post_fd_interest(self, fd, interest, user: Optional[User] = None) -> Optional[Voucher]:
        """Interest the bank paid out: Dr bank (net of tax), Dr TDS receivable, Cr Interest on Fixed Deposits."""
        if money(interest.amount) <= 0 or self.active_voucher("fd_interest", interest.id):
            return None
        sid = fd.society_id
        gross, tds = money(interest.amount), money(interest.tds)
        if tds < 0 or tds > gross:
            raise ValueError("Invalid TDS amount on FD interest")
        lines = [Line(self.accounts.default_bank(sid), debit=gross - tds)]
        if tds > 0:
            lines.append(Line(self.accounts.system_account(sid, "tds_receivable"), debit=tds))
        lines.append(Line(self.accounts.system_account(sid, "interest_fd"), credit=gross))
        return self._post(sid, "receipt", self._not_future(interest.received_on), lines,
                          narration=f"Interest on FD {fd.fd_number} ({fd.bank_name})"
                                    + (f", TDS {tds}" if tds > 0 else ""),
                          reference=fd.fd_number, source_type="fd_interest", source_id=interest.id, user=user)

    def cancel_fd_interest(self, fd, interest, user: Optional[User] = None) -> None:
        self._cancel_source("fd_interest", interest.id, f"FD {fd.fd_number} interest entry removed", user)

    def post_fd_close(self, fd, tds, user: Optional[User] = None) -> Optional[Voucher]:
        """The bank paid the deposit back: Dr bank = amount received, Dr TDS receivable, Cr the FD ledger = principal, and the
        rest is interest (Cr), or a loss on early closure (Dr) if the bank paid less than the principal plus the tax."""
        if fd.amount_received is None or self.active_voucher("fd_close", fd.id):
            return None
        sid = fd.society_id
        received, tds, principal = money(fd.amount_received), money(tds), money(fd.principal)
        lines = [Line(self.accounts.default_bank(sid), debit=received)]
        if tds > 0:
            lines.append(Line(self.accounts.system_account(sid, "tds_receivable"), debit=tds))
        lines.append(Line(self._fd_ledger(fd), credit=principal))
        interest = received + tds - principal
        interest_acc = self.accounts.system_account(sid, "interest_fd")
        if interest > 0:
            lines.append(Line(interest_acc, credit=interest))
        elif interest < 0:
            lines.append(Line(interest_acc, debit=-interest))
        return self._post(sid, "receipt", self._not_future(fd.closed_on), lines,
                          narration=f"FD {fd.fd_number} ({fd.bank_name}) {fd.status}: {received} received"
                                    + (f", TDS {tds}" if tds > 0 else ""),
                          reference=fd.fd_number, source_type="fd_close", source_id=fd.id, user=user)

    # ── Catch-up ──────────────────────────────────────────────────────────────

    def pending_count(self, society_id: UUID) -> int:
        """How many postings sync_society would make — counted in SQL, for
        the Accounts screen to show without loading every bill."""
        def posted(source_type):
            return select(Voucher.source_id).where(
                Voucher.society_id == society_id, Voucher.source_type == source_type, live_posting())

        def count(model, *conditions) -> int:
            return self.db.query(func.count(model.id)).filter(model.society_id == society_id, *conditions).scalar()

        live_bill = and_(MaintenanceBill.bill_status.in_(POSTED_BILL_STATUSES), MaintenanceBill.is_active == True)
        live_receipt = and_(PaymentReceipt.is_reversed == False, PaymentReceipt.is_active == True)
        live_online = and_(OnlinePaymentSubmission.status != ReconciliationStatus.REJECTED,
                           OnlinePaymentSubmission.is_active == True)
        n = (count(MaintenanceBill, live_bill, MaintenanceBill.id.not_in(posted("maintenance_bill")))
             + count(MaintenanceBill, not_(live_bill), MaintenanceBill.id.in_(posted("maintenance_bill")))
             + count(PaymentReceipt, live_receipt, PaymentReceipt.id.not_in(posted("payment_receipt")))
             + count(PaymentReceipt, not_(live_receipt), PaymentReceipt.id.in_(posted("payment_receipt")))
             + count(OnlinePaymentSubmission, live_online, OnlinePaymentSubmission.id.not_in(posted("online_payment")))
             + count(OnlinePaymentSubmission, not_(live_online), OnlinePaymentSubmission.id.in_(posted("online_payment")))
             + count(VendorInvoice, VendorInvoice.is_active == True, VendorInvoice.id.not_in(posted("vendor_invoice"))))
        # Payments are counted the way sync_society posts them: legacy payments (carried over from before payments
        # were recorded one by one) are left alone, so they are not pending either.
        own = and_(VendorPaymentTransaction.is_legacy == False)          # noqa: E712
        n += (count(VendorPaymentTransaction, own, VendorPaymentTransaction.is_reversed == False,         # noqa: E712
                    VendorPaymentTransaction.id.not_in(posted("vendor_payment")))
              + count(VendorPaymentTransaction, own, VendorPaymentTransaction.is_reversed == True,        # noqa: E712
                      VendorPaymentTransaction.id.in_(posted("vendor_payment"))))
        missing, left = self._shifting_unsettled(society_id)
        return n + len(missing) + len(left)

    def pending_documents(self, society_id: UUID) -> List[dict]:
        """The documents `pending_count` counts, one by one, each with why it is pending: what the banner on the
        Accounts screen is made of. Kept in step with pending_count (a test holds the two equal)."""
        def posted(source_type):
            return select(Voucher.source_id).where(
                Voucher.society_id == society_id, Voucher.source_type == source_type, live_posting())

        def rows(model, *conditions):
            return self.db.query(model).filter(model.society_id == society_id, *conditions).all()

        out: List[dict] = []

        def add(kind, number, why, amount=None, on=None, vendor=None):
            out.append({"type": kind, "number": number or "", "why": why, "vendor": vendor,
                        "amount": str(money(amount)) if amount is not None else None,
                        "date": on.isoformat() if on else None})

        live_bill = and_(MaintenanceBill.bill_status.in_(POSTED_BILL_STATUSES), MaintenanceBill.is_active == True)
        live_receipt = and_(PaymentReceipt.is_reversed == False, PaymentReceipt.is_active == True)
        live_online = and_(OnlinePaymentSubmission.status != ReconciliationStatus.REJECTED,
                           OnlinePaymentSubmission.is_active == True)

        for b in rows(MaintenanceBill, live_bill, MaintenanceBill.id.not_in(posted("maintenance_bill"))):
            add("Maintenance bill", b.invoice_number, self._bill_pending_reason(b), b.total_amount, b.bill_date)
        for b in rows(MaintenanceBill, not_(live_bill), MaintenanceBill.id.in_(posted("maintenance_bill"))):
            add("Maintenance bill", b.invoice_number, "Cancelled, but its entry is still in the books",
                b.total_amount, b.bill_date)
        for r in rows(PaymentReceipt, live_receipt, PaymentReceipt.id.not_in(posted("payment_receipt"))):
            add("Receipt", r.receipt_number, "Received, but not in the books", r.amount, r.payment_date)
        for r in rows(PaymentReceipt, not_(live_receipt), PaymentReceipt.id.in_(posted("payment_receipt"))):
            add("Receipt", r.receipt_number, "Reversed, but its entry is still in the books", r.amount, r.payment_date)
        for o in rows(OnlinePaymentSubmission, live_online, OnlinePaymentSubmission.id.not_in(posted("online_payment"))):
            add("Online payment", o.receipt_number, "Submitted, but not in the books", o.amount, o.payment_date)
        for o in rows(OnlinePaymentSubmission, not_(live_online), OnlinePaymentSubmission.id.in_(posted("online_payment"))):
            add("Online payment", o.receipt_number, "Rejected, but its entry is still in the books", o.amount,
                o.payment_date)
        for v in rows(VendorInvoice, VendorInvoice.is_active == True,                           # noqa: E712
                      VendorInvoice.id.not_in(posted("vendor_invoice"))):
            add("Vendor bill", v.invoice_number, "Recorded, but not in the books", v.total_amount, v.invoice_date,
                v.vendor.company_name if v.vendor else None)
        own = and_(VendorPaymentTransaction.is_legacy == False)          # noqa: E712
        for p in rows(VendorPaymentTransaction, own, VendorPaymentTransaction.is_reversed == False,       # noqa: E712
                      VendorPaymentTransaction.id.not_in(posted("vendor_payment"))):
            add("Vendor payment", p.invoice.invoice_number if p.invoice else p.payment_number,
                "Paid, but not in the books", p.amount, p.payment_date, p.vendor.company_name if p.vendor else None)
        for p in rows(VendorPaymentTransaction, own, VendorPaymentTransaction.is_reversed == True,        # noqa: E712
                      VendorPaymentTransaction.id.in_(posted("vendor_payment"))):
            add("Vendor payment", p.invoice.invoice_number if p.invoice else p.payment_number,
                "Reversed, but its entry is still in the books", p.amount, p.payment_date,
                p.vendor.company_name if p.vendor else None)
        missing, left = self._shifting_unsettled(society_id)
        for s in missing:
            add("Shifting receipt", s.receipt_number, "Received, but not in the books", s.amount, s.payment_date)
        for s in left:
            add("Shifting receipt", s.receipt_number, "Cancelled, but its entry is still in the books", s.amount,
                s.payment_date)
        return out

    def _bill_pending_reason(self, bill: MaintenanceBill) -> str:
        """Why a live bill is not in the books, in the words of the Accounts screen. A bill that was never issued (paid
        or part-paid while still only generated) is not "issued", and the real reason is quoted when there is one: a
        charge line nobody classified, or a ledger that was closed."""
        reasons = []
        if not bill.issued_at:
            unclassified = self._unclassified(bill)
            if unclassified:
                reasons.append(f"say whether these are funds or income - {', '.join(unclassified)}")
        reasons += self.bill_ledger_problems(bill)
        head = "Issued, but not in the books" if bill.issued_at else "Paid before it was issued, and not in the books"
        return f"{head}: {' '.join(reasons)}" if reasons else head

    def _safe_sync_post(self, hook: str, obj, user: Optional[User]) -> bool:
        try:
            getattr(self, hook)(obj, user)
            AccountingPostingErrorService(self.db).resolve(
                obj.society_id,
                {"post_bill": "maintenance_bill", "post_receipt": "payment_receipt",
                 "post_online_payment": "online_payment", "post_vendor_invoice": "vendor_invoice",
                 "post_vendor_payment": "vendor_payment",
                 "post_shifting_payment": "shifting_payment"}.get(hook, hook),
                obj.id, hook, user.id if user else None
            )
            return True
        except Exception as exc:
            source_type = {
                "post_bill": "maintenance_bill", "post_receipt": "payment_receipt",
                "post_online_payment": "online_payment", "post_vendor_invoice": "vendor_invoice",
                "post_vendor_payment": "vendor_payment", "post_shifting_payment": "shifting_payment",
            }.get(hook, hook)
            AccountingPostingErrorService(self.db).record(obj.society_id, source_type, obj.id, hook, exc)
            logger.exception("[accounts] sync posting %s failed for %s", hook, obj.id)
            number = (getattr(obj, "invoice_number", None) or getattr(obj, "payment_number", None)
                      or getattr(obj, "receipt_number", None) or "")
            vendor = getattr(getattr(obj, "invoice", None), "vendor", None) or getattr(obj, "vendor", None)
            self.failures.append({
                "type": {"maintenance_bill": "Maintenance bill", "payment_receipt": "Receipt",
                         "online_payment": "Online payment", "vendor_invoice": "Vendor bill",
                         "vendor_payment": "Vendor payment",
                         "shifting_payment": "Shifting receipt"}.get(source_type, source_type),
                "number": number, "vendor": getattr(vendor, "company_name", None),
                "message": str(getattr(exc, "detail", None) or exc) or type(exc).__name__,
            })
            return False

    def _unclassified(self, bill: MaintenanceBill) -> list:
        from app.modules.billing.services.credit_ledger import unissued_problems     # it imports this module
        return sorted(set(unissued_problems(self.db, bill)))

    def sync_society(self, society_id: UUID, user: Optional[User] = None, dry_run: bool = False) -> dict:
        """Post every automatic voucher that's missing and cancel the ones
        whose bill or payment was cancelled. Idempotent. With dry_run, only
        counts what would change."""
        counts = {"bills": 0, "bills_cancelled": 0, "receipts": 0, "receipts_cancelled": 0,
                  "vendor_bills": 0, "vendor_payments": 0}
        self.failures = []
        self.accounts.ensure_chart(society_id)

        def active_ids(source_type):
            return {sid for (sid,) in self.db.query(Voucher.source_id).filter(
                Voucher.society_id == society_id, Voucher.source_type == source_type, live_posting())}

        posted_bills = active_ids("maintenance_bill")
        for bill in self.db.query(MaintenanceBill).filter(MaintenanceBill.society_id == society_id).order_by(
                MaintenanceBill.bill_date, MaintenanceBill.created_at):
            live = bill.bill_status in POSTED_BILL_STATUSES and bill.is_active
            if live and bill.id not in posted_bills:
                # A bill paid without ever being issued has not passed the check that issuing makes
                unclassified = [] if bill.issued_at else self._unclassified(bill)
                if unclassified:
                    self.failures.append({
                        "type": "Maintenance bill", "number": bill.invoice_number, "vendor": None,
                        "message": f"Not posted: say whether these are funds or income - {', '.join(unclassified)}",
                    })
                    continue
                counts["bills"] += 1
                if not dry_run:
                    self._safe_sync_post("post_bill", bill, user)
            elif not live and bill.id in posted_bills:
                counts["bills_cancelled"] += 1
                if not dry_run:
                    self.cancel_bill(bill, user)

        for source_type, model, is_live in (
            ("payment_receipt", PaymentReceipt, lambda p: not p.is_reversed and p.is_active),
            ("online_payment", OnlinePaymentSubmission,
             lambda p: p.status != ReconciliationStatus.REJECTED and p.is_active),
        ):
            posted = active_ids(source_type)
            for p in self.db.query(model).filter(model.society_id == society_id).order_by(model.payment_date):
                if is_live(p) and p.id not in posted:
                    counts["receipts"] += 1
                    if not dry_run:
                        self._safe_sync_post("post_receipt" if source_type == "payment_receipt" else "post_online_payment", p, user)
                elif not is_live(p) and p.id in posted:
                    counts["receipts_cancelled"] += 1
                    if not dry_run:
                        self._cancel_source(source_type, p.id, "Payment reversed or rejected", user)

        missing, left = self._shifting_unsettled(society_id)
        counts["receipts"] += len(missing)
        counts["receipts_cancelled"] += len(left)
        if not dry_run:
            for payment in missing:
                self._safe_sync_post("post_shifting_payment", payment, user)
            for payment in left:
                voucher = self._standing_shifting_voucher(payment.id)
                void = self.accounts.void if voucher.approval_status == "approved" else self.accounts.cancel
                void(voucher, "Shifting receipt cancelled", user)

        posted_invoices = active_ids("vendor_invoice")
        for inv in self.db.query(VendorInvoice).filter(
                VendorInvoice.society_id == society_id, VendorInvoice.is_active == True):
            if inv.id not in posted_invoices:
                counts["vendor_bills"] += 1
                if not dry_run:
                    self._safe_sync_post("post_vendor_invoice", inv, user)

        posted_payments = active_ids("vendor_payment")
        for payment in self.db.query(VendorPaymentTransaction).filter(
                VendorPaymentTransaction.society_id == society_id,
                VendorPaymentTransaction.is_legacy == False).order_by(
                    VendorPaymentTransaction.payment_date,
                    VendorPaymentTransaction.created_at):
            if not payment.is_reversed and payment.id not in posted_payments:
                counts["vendor_payments"] += 1
                if not dry_run:
                    self._safe_sync_post("post_vendor_payment", payment, user)
            elif payment.is_reversed and payment.id in posted_payments:
                counts["vendor_payments"] += 1
                if not dry_run:
                    self.reverse_vendor_payment(payment, payment.reversal_reason or "Payment reversed", user)

        # `total` is what was attempted; `failed` of those could not be posted and stay on the pending list.
        counts["total"] = sum(counts.values())
        counts["failed"] = len(self.failures)
        counts["errors"] = list(self.failures)
        return counts
