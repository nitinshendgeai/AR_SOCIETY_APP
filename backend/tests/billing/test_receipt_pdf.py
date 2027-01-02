"""Payment receipts — a document of their own, never part of the maintenance
bill, in the society's own receipt format: receipt no. and date, member and
flat, amount in figures and words, what it was paid towards (a bill, or on
account), payment mode, cheque no. / reference and bank, "Subject to
Realisation of Cheque", and the signature lines."""
import re
from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest

from app.modules.billing.models.billing import MaintenanceBill, PaymentMode, PaymentReceipt
from app.modules.billing.services.billing_service import BillingService
from app.modules.billing.services.receipt_pdf import generate_payment_receipt_pdf
from tests.billing.test_maintenance_billing import _generated_cycle


def _text(pdf: bytes) -> str:
    runs = re.findall(rb"\((.*?)\) Tj", pdf)
    text = " ".join(r.decode("latin1").replace("\\(", "(").replace("\\)", ")") for r in runs)
    return " ".join(text.split())


def _receipt_text(db, receipt_number):
    payment = BillingService(db).get_payment_by_receipt_number(receipt_number)
    return _text(generate_payment_receipt_pdf(payment, compress=False))


def _record(client, headers, flat_id, **extra):
    data = {"flat_id": str(flat_id), "amount": "2854.00", "payment_date": "2026-07-28",
            "payment_mode": "cash", **extra}
    r = client.post("/api/v1/billing/online-payments", data=data, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def test_receipt_on_billing_by_cheque(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "rc1")
    society.registration_number = "BOM/WR/HSG/TC/10133/98-99"
    db.commit()
    client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=manager["headers"])
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one()
    rec = _record(client, manager["headers"], flat1.id, bill_id=str(bill.id), payment_mode="cheque",
                  transaction_ref="004512", bank_name="UBI, Dahisar (E)")

    text = _receipt_text(db, rec["receipt_number"])
    for expected in [
        "MB SOCIETY RC1", "Regn. No.: BOM/WR/HSG/TC/10133/98-99",
        "RESIDENT COPY", "MAINTENANCE RECEIPT", f"Receipt No. {rec['receipt_number']} Date 28/07/2026",
        "Received with thanks from Asha Rao", "Flat No. Tower A 101 Bill Period",
        "Rs. 2,854", "Rupees Two Thousand Eight Hundred Fifty Four Only",
        f"MAINTENANCE CHARGES - Bill No. {bill.invoice_number}",
        "Cash GPay / UPI RTGS / NEFT Cheque", "Transaction / Cheque No. 004512",
        "Remarks UBI, Dahisar (E) | Subject to Realisation of Cheque",
        "Receiver / Office Authorised Signature",
    ]:
        assert expected in text, expected


def test_receipt_on_account(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "rc2")
    rec = _record(client, manager["headers"], flat2.id, amount="1500.00", purpose="parking")
    text = _receipt_text(db, rec["receipt_number"])
    for expected in ["PARKING RECEIPT", "Received with thanks from Vik Mehta", "Flat No. Tower A 102",
                     "Rs. 1,500", "Rupees One Thousand Five Hundred Only", "PARKING CHARGES - RECEIVED ON ACCOUNT",
                     "Transaction / Cheque No. -"]:
        assert expected in text, expected
    assert "Bill No." not in text and "Subject to Realisation" not in text and "Bill Period" not in text


def test_returned_cheque_receipt_prints_cancelled(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "rc3")
    client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=manager["headers"])
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one()
    db.add(PaymentReceipt(society_id=society.id, bill_id=bill.id, flat_id=flat1.id, receipt_number="RC3-1",
                          payment_date=date(2026, 7, 28), amount=Decimal("2854.00"),
                          payment_mode=PaymentMode.CHEQUE, cheque_number="7788", bank_name="SBI",
                          is_reversed=True, reversed_reason="Cheque returned unpaid"))
    db.commit()
    text = _receipt_text(db, "RC3-1")
    assert "Transaction / Cheque No. 7788" in text and "SBI" in text and "CANCELLED: Cheque returned unpaid" in text


def test_receipt_download_is_limited_to_the_flat(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "rc4")
    rec = _record(client, manager["headers"], flat1.id)
    url = f"/api/v1/billing/receipts/{rec['receipt_number']}/pdf"
    for who, code in ((manager, 200), (resident, 200), (other, 404)):
        r = client.get(url, headers=who["headers"])
        assert r.status_code == code, (who, r.text)
    r = client.get(url, headers=resident["headers"])
    assert r.headers["content-type"] == "application/pdf" and r.content[:4] == b"%PDF"
    assert client.get("/api/v1/billing/receipts/NOPE-1/pdf", headers=manager["headers"]).status_code == 404


@pytest.mark.parametrize("amount,stamped", [("5000.00", False), ("5000.01", True), ("11790.00", True)])
def test_revenue_stamp_space_only_above_five_thousand(client, db, amount, stamped):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, f"rs{amount[:-3]}{amount[-2:]}")
    rec = _record(client, manager["headers"], flat2.id, amount=amount)
    assert ("Revenue Stamp" in _receipt_text(db, rec["receipt_number"])) is stamped
