"""A shifting payment as the society's receipt: the same layout as every other receipt, with its own title and wording."""
from sqlalchemy.orm import Session

from app.modules.billing.models.billing import PaymentMode
from app.modules.billing.services.receipt_pdf import generate_payment_receipt_pdf
from app.modules.shifting.models.shifting import TYPE_LABELS, ShiftingPayment
from app.modules.shifting.services.payments import posting_status, voucher_of

_POSTING_MARK = {
    "pending_verification": "PENDING VERIFICATION: received, not yet approved in the books of account.",
    "rejected": "NOT POSTED: the accounts entry for this receipt was rejected. Please contact the society office.",
    "not_posted": "PENDING POSTING: received, not yet entered in the books of account.",
}


class ShiftingReceipt:
    """What `generate_payment_receipt_pdf` reads from a payment."""
    bill = None
    title = "SHIFTING CHARGES RECEIPT"
    cheque_number = None

    def __init__(self, db: Session, payment: ShiftingPayment):
        req = payment.request
        self.society, self.flat = payment.society, payment.flat
        self.receipt_number, self.payment_date = payment.receipt_number, payment.payment_date
        self.amount, self.payment_mode = payment.amount, PaymentMode(payment.mode)
        self.transaction_ref, self.bank_name = payment.transaction_ref, payment.bank_name
        self.payer_name = req.owner_name
        kind = TYPE_LABELS[req.shifting_type]
        self.towards = f"{kind.upper()} CHARGES - Request No. {req.request_number}"
        self.note = f"Amount received towards {kind} Charges of the society."
        self.period_field = ("Shifting", kind.replace(" Shifting", ""))
        received = payment.receiver.full_name if payment.receiver else "-"
        self.remarks = [f"Tenant: {req.tenant_name}", f"Received by: {received}"]
        self.cancel_mark = (payment.cancel_reason or "Receipt cancelled") if payment.cancelled_at else None
        status = posting_status(payment, voucher_of(db, payment.id))
        self.posting_mark = _POSTING_MARK.get(status)


def shifting_receipt_pdf(db: Session, payment: ShiftingPayment, *, compress: bool = True) -> bytes:
    return generate_payment_receipt_pdf(ShiftingReceipt(db, payment), compress=compress)
