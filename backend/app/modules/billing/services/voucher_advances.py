"""Turn an advance that was entered in Accounts as a Receipt voucher into a payment recorded in Billing.

A Receipt voucher (bank/cash Dr, Members' Dues Cr tagged with a flat) puts the flat in credit in the books, but Billing
has no payment to set off against its bills, so they stay unpaid. Converting cancels that voucher and records the same
money — same flat, amount, date, reference and bank/cash ledger — as an Online Payment, which posts its own receipt and
sets the money off against the flat's open bills, oldest first (what is left stays as the flat's advance).

Only the plain shape is converted: one bank/cash line and one Members' Dues line, approved, not posted by the app, in
an open year. Anything else is listed as skipped with the reason, to be handled by hand."""
from datetime import date
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.user import User
from app.modules.accounts.models.accounts import Voucher
from app.modules.accounts.services.accounts_service import AccountsService
from app.modules.billing.models.billing import ChargeType, PaymentMode
from app.modules.billing.services.bill_pdf import flat_label
from app.modules.billing.services.billing_service import BillingService
from app.models.flat import Flat


def _shape(v: Voucher, dues_id: UUID):
    """(bank/cash ledger, flat id, amount) for a plain advance voucher, else None."""
    if len(v.entries) != 2:
        return None
    debit = [e for e in v.entries if e.debit and e.debit > 0]
    credit = [e for e in v.entries if e.credit and e.credit > 0]
    if len(debit) != 1 or len(credit) != 1:
        return None
    d, c = debit[0], credit[0]
    if not d.account.is_cash_or_bank or c.account_id != dues_id or not c.flat_id or d.debit != c.credit:
        return None
    return d.account, c.flat_id, Decimal(c.credit)


def voucher_advance_flats(db: Session, society_id: UUID) -> dict:
    """{flat_id: total} of the plain advance vouchers still standing in Accounts — the ones Convert would turn into
    Billing payments. Counted per voucher, not from the flat's balance: a voucher smaller than the bill leaves the
    flat owing in the books, yet its money is still not set off in Billing."""
    dues = AccountsService(db).system_account(society_id, "members_dues")
    out: dict = {}
    for v in db.query(Voucher).filter(Voucher.society_id == society_id, Voucher.voucher_type == "receipt",
                                      Voucher.source_type.is_(None), Voucher.is_cancelled == False,  # noqa: E712
                                      Voucher.reversal_of_id.is_(None), Voucher.reversed_at.is_(None),
                                      Voucher.approval_status == "approved"):
        shape = _shape(v, dues.id)
        if shape:
            out[shape[1]] = out.get(shape[1], Decimal(0)) + shape[2]
    return out


def convert_voucher_advances(db: Session, society_id: UUID, user: User, dry_run: bool = False,
                             flat_id: Optional[UUID] = None) -> dict:
    accounts = AccountsService(db)
    dues = accounts.system_account(society_id, "members_dues")
    q = db.query(Voucher).filter(Voucher.society_id == society_id, Voucher.voucher_type == "receipt",
                                 Voucher.source_type.is_(None), Voucher.is_cancelled == False,  # noqa: E712
                                 Voucher.reversal_of_id.is_(None), Voucher.reversed_at.is_(None),
                                 Voucher.approval_status == "approved")
    vouchers: List[Voucher] = q.order_by(Voucher.voucher_date, Voucher.created_at).all()
    service = BillingService(db)
    converted, skipped = [], []
    for v in vouchers:
        shape = _shape(v, dues.id)
        if shape is None:
            if any(e.account_id == dues.id and e.credit for e in v.entries):
                skipped.append({"voucher": v.voucher_number, "reason": "not a plain one-flat advance; handle by hand"})
            continue
        ledger, fid, amount = shape
        if flat_id and fid != flat_id:
            continue
        flat = db.get(Flat, fid)
        row = {"voucher": v.voucher_number, "flat_id": str(fid), "amount": str(amount),
               "flat_label": flat_label(flat) if flat else "", "date": v.voucher_date.isoformat()}
        if accounts.is_closed(society_id, v.voucher_date):
            skipped.append({**row, "reason": "its financial year is closed"})
            continue
        if dry_run:
            converted.append(row)
            continue
        mode = PaymentMode.CASH if ledger.is_cash else PaymentMode.BANK_TRANSFER
        try:
            accounts.cancel(v, f"Converted to a Billing payment so the advance is set off against the bills", user)
            sub = service.create_online_payment_submission(
                flat_id=fid, amount=amount, payment_date=v.voucher_date, payment_mode=mode,
                transaction_ref=v.reference, bank_name=None,
                notes=f"Advance converted from voucher {v.voucher_number}", user=user,
                purpose=ChargeType.MAINTENANCE, deposit_account_id=ledger.id, require_screenshot=False)
        except HTTPException as exc:
            db.rollback()
            skipped.append({**row, "reason": str(exc.detail)})
            continue
        converted.append({**row, "receipt_number": sub.receipt_number})
    return {"converted": converted, "skipped": skipped, "dry_run": dry_run}
