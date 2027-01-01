"""Maintenance bill PDF — laid out like a Mumbai housing society's
maintenance bill: letterhead band, member and bill details, the fixed bill
heads (monthly expenses together as "Maintenance Charges", 0.00 for heads
not charged), current bill / arrears / interest / total payable, the notes,
and the flat's last receipt."""
import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest

from app.models.resident import Resident

from app.modules.billing.models.billing import (
    ChargeType, InvoiceLineItem, MaintenanceBill, OnlinePaymentSubmission, PaymentAllocation, PaymentMode,
    PaymentReceipt,
)
from app.modules.billing.services.bill_pdf import (
    _bill_month, _inr, amount_in_words, bill_head, generate_maintenance_bill_pdf, rs_in_words,
)
from app.modules.billing.services.billing_service import BillingService
from tests.billing.ledgers import classify_head
from tests.billing.test_maintenance_billing import _charge, _cycle, _generated_cycle, _rig


def _text(pdf: bytes) -> str:
    """The text runs of an uncompressed PDF, joined with '|'."""
    runs = re.findall(rb"\((.*?)\) Tj", pdf)
    return "|".join(r.decode("latin1").replace("\\(", "(").replace("\\)", ")") for r in runs)


def test_amounts_use_indian_grouping_and_words():
    assert _inr(1234567.8) == "12,34,567.80"
    assert _inr(999) == "999.00"
    assert amount_in_words(6815.46) == "Rupees Six Thousand Eight Hundred Fifteen and Paise Forty Six Only"
    assert amount_in_words(100000) == "Rupees One Lakh Only"
    assert amount_in_words(12345678) == \
        "Rupees One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight Only"
    assert rs_in_words(3155) == "Rs. Three Thousand One Hundred Fifty Five only."


class _WithLayout:
    """The society's settings, printed in the given layout. `layout=None` prints whichever the society has stored."""
    def __init__(self, base, layout):
        self._base, self.bill_layout = base, layout

    def __getattr__(self, name):
        return getattr(self._base, name)


def _with_layout(settings, layout):
    return _WithLayout(settings, layout) if layout else settings


def _bill_pdf(db, bill_id, layout="standard"):
    """The bill and its text; wrapped lines re-joined, runs of spaces collapsed."""
    svc = BillingService(db)
    bill = svc.get_bill(bill_id)
    pdf = generate_maintenance_bill_pdf(bill, _with_layout(svc.get_maintenance_settings(bill.society_id), layout),
                                        compress=False, **svc._bill_print_context(bill))
    return bill, " ".join(_text(pdf).replace("|", " ").split())


def test_monthly_expenses_share_one_head_and_levies_keep_their_own():
    def head(desc, charge_type=ChargeType.OTHER, code=None):
        return bill_head(SimpleNamespace(description=desc, charge_type=charge_type), code)

    for desc, ctype, code in [("Service Charges", ChargeType.MAINTENANCE, "service_charges"),
                              ("Lift Maintenance", ChargeType.MAINTENANCE, "lift_maintenance"),
                              ("Building Insurance", ChargeType.OTHER, "insurance"),
                              ("Clubhouse", ChargeType.AMENITIES, None)]:
        assert head(desc, ctype, code) == "Maintenance Charges", desc
    # water is not folded into the maintenance head: non-occupancy charges are worked out on the service charges
    assert head("Water Charges", ChargeType.WATER, "water_charges") == "Water Charges"
    assert head("Water", ChargeType.WATER) == "Water Charges"
    assert head("Property Tax", ChargeType.OTHER, "property_tax") == "Property Tax"
    assert head("Municipal Tax") == "Property Tax"
    assert head("Sinking Fund", ChargeType.SINKING_FUND) == "Sinking Fund"
    assert head("Repairs & Maintenance Fund", ChargeType.REPAIR_FUND) == "Repair & Maintenance Fund"
    assert head("Non-occupancy charges (10% of service charges)", ChargeType.MAINTENANCE) == "Non Occupancy Charges"
    assert head("Parking Charges", ChargeType.PARKING) == "Parking Charges"
    assert head("Cheque Bounce Charges") == "Cheque Bounce Charges"
    assert head("In & Out Charges") == "In & Out Charges"
    assert head("Festival Fund") == "Other Charges"
    # A head the society made itself, and fire / pest / CCTV, are running costs when their type says Maintenance
    for code in ("legal", "main_gate_security", "fire_safety", "pest_control", "cctv"):
        assert head("Own head", ChargeType.MAINTENANCE, code) == "Maintenance Charges", code
    assert head("Own head", ChargeType.OTHER, "legal") == "Other Charges"
    assert head("Contingency Fund") == "Contingency Fund"
    assert head("Reserve", ChargeType.OTHER, "contingency_fund") == "Contingency Fund"
    assert head("Legal Charges", ChargeType.OTHER, "education_fund") == "Maintenance Charges"


def test_bill_layout_heads_totals_and_notes(client, db):
    society, flat1, flat2, manager, resident, other = _rig(db, "pdf1")
    society.registration_number = "MUM/HSG/TC/9876/2015"
    society.address, society.city, society.pincode = "Plot 7, Sector 3", "Navi Mumbai", "400703"
    society.gst_number = "27AAAAA0000A1Z5"
    flat1.area_sqft = 437
    db.commit()
    h = manager["headers"]
    _charge(client, h, society.id, amount="2500.00")
    _charge(client, h, society.id, name="Water", amount="300.00", tax="18", charge_type="water")
    _charge(client, h, society.id, name="Sinking Fund", amount="100.00", charge_type="sinking_fund")
    classify_head(db, client, h, society.id, _charge(client, h, society.id, name="Festival Fund", amount="50.00",
                                                   charge_type="other"), "Other Charges Recovered")
    r = client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={
        "bank_account_name": "MB Society pdf1 CHS Ltd", "bank_name": "Saraswat Bank",
        "bank_account_number": "1234 5678 9012", "bank_ifsc": "srcb0000123", "upi_id": "mbsociety@sbi",
        "interest_rate_pct": "21", "interest_grace_days": 5,
        "bill_notes": "Parking stickers are issued at the office.",
    }, headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["bank_ifsc"], r.json()["bank_account_number"]) == ("SRCB0000123", "123456789012")
    cycle_id = _cycle(client, h, society.id).json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=h)
    bill_id = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one().id

    bill, text = _bill_pdf(db, bill_id)
    cycle = bill.cycle
    for expected in [
        "MB SOCIETY PDF1",
        # letterhead: name, then Regn. No. | PAN | GSTIN, then the address, each on its own centred line
        "MB SOCIETY PDF1 Regn. No. MUM/HSG/TC/9876/2015 GSTIN: 27AAAAA0000A1Z5 "
        "PLOT 7, SECTOR 3, NAVI MUMBAI, MAHARASHTRA 400703",
        "Maintenance Bill / Tax Invoice",           # the water head carries 18% GST
        "SAC Code : 999598", "Place of Supply : Maharashtra (27)",
        "Name : Asha Rao", "Flat No. : Tower A 101", "Area sq ft : 437",
        f"Bill No. : {bill.invoice_number}", f"Bill Date : {bill.bill_date:%d-%b-%Y}",
        f"Due Date : {bill.due_date:%d-%b-%Y}",
        f"Bill Period : {cycle.cycle_start:%d-%b-%Y} to {cycle.cycle_end:%d-%b-%Y}",
        "No Head Amount (Rs.)",
        # Maintenance (the monthly expenses) on one head, Water on its own, levies on their own heads. Largest amount
        # first, the heads with nothing charged (0.00) after them in the usual head order, then the GST rows.
        "1 Maintenance Charges 2,500.00 2 Water Charges 300.00 3 Sinking Fund 100.00 4 Other Charges 50.00 "
        "5 Repair & Maintenance Fund 0.00 6 Contingency Fund 0.00 7 Property Tax 0.00 8 Non Occupancy Charges 0.00 "
        "9 Parking Charges 0.00 10 Cheque Bounce Charges 0.00 11 In & Out Charges 0.00 12 CGST @ 9% 27.00 "
        "13 SGST @ 9% 27.00",
        "Current Bill Amount 3,004.00 Arrears/Advances 0.00 Current Interest/ Late Fees 0.00 "
        "Previous Interest/ Late Fees 0.00 Total Maintenance Payable Amount Rs. 3,004.00",
        "Notes * We recommend payment through NEFT, giving following details",
        "(a) Beneficiary Name: MB SOCIETY PDF1 CHS LTD",
        "(b) Account No: 123456789012 with IFSC Code: SRCB0000123",
        "(c) Bank: Saraswat Bank", "(d) UPI ID: mbsociety@sbi",
        "* Interest @ 21% p.a. will be charged on dues not paid by the due date (grace period 5 days).",
        "* Outstanding dues are subject to final audit.",
        "* Parking stickers are issued at the office.",
        "This is a Computer Generated bill, hence no signature is required.",
    ]:
        assert expected in text, expected
    assert "within 7 days" not in text
    assert "Last Receipt:" not in text          # the flat has paid nothing
    assert "Virtual A/c No." not in text        # the flat has none


def test_virtual_account_number_on_the_bill(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "pdf5")
    flat1.virtual_account_number = "SHARA0101"
    db.commit()
    r = client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={
        "bank_account_name": "MB Society pdf5 CHS Ltd", "bank_account_number": "123456789012",
        "bank_ifsc": "SVCB0000045", "bank_name": "SVC Co-Op Bank Ltd",
    }, headers=manager["headers"])
    assert r.status_code == 200, r.text
    bill_id = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one().id

    _, text = _bill_pdf(db, bill_id)
    assert "Virtual A/c No.(VAN) : SHARA0101" in text
    # Members pay to the flat's VAN, not the society's account number
    assert "(b) Account No: Virtual Ac No Mentioned Above in Bill with IFSC Code: SVCB0000045" in text
    assert "123456789012" not in text


def test_member_fallback_and_own_payments_not_listed(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "pdf2")
    client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=manager["headers"])
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat2.id).one()
    r = client.post("/api/v1/billing/online-payments", data={
        "flat_id": str(flat2.id), "amount": "1000.00", "payment_date": str(date.today()),
        "payment_mode": "cash", "bill_id": str(bill.id),
    }, headers=manager["headers"])
    assert r.status_code == 201, r.text
    # A bill not linked to a resident is addressed to the flat's primary owner.
    bill.resident_id = None
    db.add(Resident(full_name="Zed Tenant", flat_id=flat2.id, resident_type="family"))
    db.commit()
    db.expire_all()

    bill, text = _bill_pdf(db, bill.id)
    assert "Name : Vik Mehta" in text
    # A payment dated the day the bill was generated is the flat's last receipt.
    assert f"Last Receipt: Bill No. {bill.invoice_number}" in text and r.json()["receipt_number"] in text


def test_arrears_interest_and_last_receipt(client, db):
    """Arrears print without the interest billed earlier and still unpaid,
    which shows as Previous Interest; the flat's last receipt is at the foot."""
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "pdf4")
    client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=manager["headers"])
    first = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one()
    # Interest billed on the first bill, and a part payment by cheque
    db.add(InvoiceLineItem(bill_id=first.id, charge_type=ChargeType.PENALTY, description="Interest on arrears",
                           unit_rate=46, amount=46, total=46))
    first.total_amount += 46
    db.add(PaymentReceipt(society_id=society.id, bill_id=first.id, flat_id=flat1.id, receipt_number="10763",
                          payment_date=date(2026, 7, 28), amount=Decimal("2000.00"),
                          payment_mode=PaymentMode.CHEQUE, cheque_number="004512", bank_name="UBI"))
    first.paid_amount = Decimal("2000.00")
    first.outstanding = first.total_amount - first.paid_amount       # 2,854 + 46 - 2,000 = 900
    db.commit()

    second_cycle = _cycle(client, manager["headers"], society.id, name="Nov 2026").json()["id"]
    r = client.post(f"/api/v1/billing/cycles/{second_cycle}/generate-bills", headers=manager["headers"])
    assert r.status_code == 200, r.text
    second = db.query(MaintenanceBill).filter_by(cycle_id=UUID(second_cycle), flat_id=flat1.id).one()
    assert second.previous_dues == Decimal("900.00")

    _, text = _bill_pdf(db, second.id)
    for expected in [
        "Current Bill Amount 2,854.00 Arrears/Advances 854.00 Current Interest/ Late Fees 0.00 "
        "Previous Interest/ Late Fees 46.00 Total Maintenance Payable Amount Rs. 3,754.00",
        f"Last Receipt: Bill No. {first.invoice_number}",
        "Receipt No. Date Amount Tra. Type Reference No. Cheque Bank Name Narration:",
        "10763 28-Jul-26 2,000.00 CHEQUE 004512 UBI Maintenance payment",
    ]:
        assert expected in text, expected


def test_bill_payment_details_are_validated(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "pdf3")
    for field, bad in (("bank_ifsc", "SBI123"), ("upi_id", "no-at-sign"), ("bank_account_number", "12AB")):
        r = client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={field: bad},
                       headers=manager["headers"])
        assert r.status_code == 422, (field, r.text)
    r = client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={"upi_id": "  "},
                   headers=manager["headers"])
    assert r.status_code == 200 and r.json()["upi_id"] is None


# ── The member's name block: every owner on a line of their own, aligned, and inside the box ──────────────────

def _first_bill(client, db, tag):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, tag)
    client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=manager["headers"])
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one()
    return society, flat1, bill


def test_each_owner_prints_on_a_line_of_their_own(client, db):
    from app.models.resident import ResidentType
    society, flat1, bill = _first_bill(client, db, "pdfn1")
    db.add(Resident(full_name="Vikram Rao", flat_id=flat1.id, resident_type=ResidentType.CO_OWNER))
    db.add(Resident(full_name="Tara Rao", flat_id=flat1.id, resident_type=ResidentType.FAMILY))
    db.commit()
    db.expire_all()
    _, text = _bill_pdf(db, bill.id)
    # the resident it was raised to first, then the other owner; a family member is not an owner, so not on the bill
    assert "Name : Asha Rao Vikram Rao Flat No. :" in text
    assert "Tara Rao" not in text


def test_a_name_entered_as_two_owners_is_split_onto_two_lines(client, db):
    society, flat1, bill = _first_bill(client, db, "pdfn2")
    bill.resident.full_name = "Nitin Baban Shendge & Jayashri Nitin Shendge"
    db.commit()
    db.expire_all()
    _, text = _bill_pdf(db, bill.id)
    assert "Name : Nitin Baban Shendge Jayashri Nitin Shendge Flat No. :" in text
    assert "&" not in text.split("Flat No.")[0]


def test_a_family_members_bill_carries_only_that_person(client, db):
    from app.models.resident import ResidentType
    society, flat1, bill = _first_bill(client, db, "pdfn3")
    tenant = Resident(full_name="Tara Rao", flat_id=flat1.id, resident_type=ResidentType.FAMILY)
    db.add(tenant)
    db.commit()
    bill.resident_id = tenant.id
    db.commit()
    db.expire_all()
    _, text = _bill_pdf(db, bill.id)
    assert "Name : Tara Rao Flat No. :" in text
    assert "Asha Rao" not in text


def test_the_details_box_keeps_each_column_inside_its_half(client, db):
    """A long name used to run past the left half and print over 'Bill No.'. Both halves are measured as laid out."""
    from reportlab.lib.pagesizes import A4
    from app.modules.billing.services.bill_pdf import PAGE_MARGINS, bill_story
    society, flat1, bill = _first_bill(client, db, "pdfn4")
    bill.resident.full_name = "Chandrashekhar Venkataraghavan Subramaniam & Lakshmi Narayanan Venkataraghavan Iyer"
    flat1.virtual_account_number = "SHARA0101"
    db.commit()
    db.expire_all()
    svc = BillingService(db)
    bill = svc.get_bill(bill.id)
    width = A4[0] - PAGE_MARGINS["leftMargin"] - PAGE_MARGINS["rightMargin"]
    story = bill_story(bill, _with_layout(svc.get_maintenance_settings(bill.society_id), "standard"), width,
                       **svc._bill_print_context(bill))
    (frame,) = story                                 # the whole bill sits in one frame, which fits it to a page
    box = next(f for f in frame._content if getattr(f, "_cellvalues", None) and len(f._cellvalues[0]) == 2
               and hasattr(f._cellvalues[0][0], "_cellvalues"))
    left, right = box._cellvalues[0]
    inner = width * 0.5 - 18                         # a half, less the box's padding (12 left, 6 right)
    for table in (left, right):
        w, _ = table.wrap(width, 10_000)
        assert w <= inner + 0.01, (w, inner)
    # the two long names are two lines each, so the left block runs to more than the four lines it would take if they
    # did not wrap (rows with nothing to show - area, mobile, e-mail - are left out)
    assert left.wrap(width, 10_000)[1] > 4 * 12.1


# ── The classic layout ────────────────────────────────────────────────────────

def _classic(client, db, tag, **settings):
    """A society on the classic layout with its first bill issued: (society, flat1, manager, bill, cycle_id)."""
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, tag)
    r = client.put(f"/api/v1/billing/maintenance-settings/{society.id}",
                   json={"bill_layout": "classic", **settings}, headers=manager["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["bill_layout"] == "classic"
    client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=manager["headers"])
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one()
    return society, flat1, manager, bill, cycle_id


def test_the_layout_is_a_setting_standard_unless_chosen(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "pdfl0")
    h = manager["headers"]
    assert client.get(f"/api/v1/billing/maintenance-settings/{society.id}", headers=h).json()["bill_layout"] == "standard"
    assert client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={"bill_layout": "fancy"},
                      headers=h).status_code == 422
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one()
    _, text = _bill_pdf(db, bill.id, layout=None)               # a society that never chose prints Standard
    assert "Maintenance Bill" in text and "Notes *" in text.replace("Notes * ", "Notes *")
    assert "P A R T I C U L A R S" not in text
    # ... and can pick Boxed
    assert client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={"bill_layout": "boxed"},
                      headers=h).json()["bill_layout"] == "boxed"
    _, text = _bill_pdf(db, bill.id, layout=None)
    assert "P A R T I C U L A R S" in text and "Terms & Conditions :" in text


def test_classic_layout_lists_every_head_and_the_totals(client, db):
    society, flat1, manager, bill, cycle_id = _classic(
        client, db, "pdfl1", bank_account_number="520101046817693", bank_ifsc="UBIN0904309", bank_name="Union Bank")
    society.registration_number = "BOM/WR/HSG/TC/10133/98-99"
    flat1.area_sqft = 437
    db.commit()
    db.expire_all()
    svc = BillingService(db)
    bill = svc.get_bill(bill.id)
    pdf = generate_maintenance_bill_pdf(bill, svc.get_maintenance_settings(bill.society_id), compress=False,
                                        **{**svc._bill_print_context(bill),
                                           "element_codes": {"Maintenance": "service_charges", "Water": "water_charges",
                                                             "Festival Fund": "other", "Legal Charges": "other"}})
    text = " ".join(_text(pdf).replace("|", " ").split())
    for expected in [
        "MB SOCIETY PDFL1", "Regn. No. BOM/WR/HSG/TC/10133/98-99",
        _bill_month(bill),                              # "Bill for the Period Oct-2026 to Nov-2026" for a 30-day cycle
        "Name : Asha Rao FLAT NO Tower A 101",
        f"Bill No. : {bill.invoice_number}", f"Bill Date : {bill.bill_date:%d/%m/%Y}",
        f"Due Date : {bill.due_date:%d/%m/%Y}", "Area Carpet : 437 Sq. Feet",
        "P a r t i c u l a r s Amount (in Rs.)",
        "Maintenance 2,500.00 Water 300.00",               # the heads as the society named them, not grouped
        "Festival Fund 0.00", "Legal Charges 0.00",         # heads not charged this time print 0.00
        "CGST @ 9% 27.00", "SGST @ 9% 27.00", "SAC Code : 999598", "Place of Supply : Maharashtra",
        "Total : 2,854.00", "Arrears / Advance : 0.00", "Accumulated Interest : 0.00",
        "Current Interest / Late Fees : 0.00", "Grand Total : 2,854.00",
        "Rs. Two Thousand Eight Hundred Fifty Four only.",
        "Notes :", "1. Interest @ 12% p.a.", "NEFT to MB SOCIETY PDFL1",
        "A/c No. 520101046817693", "IFSC UBIN0904309",
        "Outstanding dues are subject to final audit.",
        "HON. SECRETARY / TREASURER / CHAIRMAN",
    ]:
        assert expected in text, expected
    # the standard layout's own furniture is not there
    assert "Current Bill Amount" not in text and "Computer Generated" not in text


def test_classic_layout_prints_the_last_receipt_slip(client, db):
    society, flat1, manager, first, cycle_id = _classic(client, db, "pdfl2")
    db.add(PaymentReceipt(society_id=society.id, bill_id=first.id, flat_id=flat1.id, receipt_number="10905",
                          payment_date=date(2026, 9, 28), amount=Decimal("2000.00"),
                          payment_mode=PaymentMode.CHEQUE, cheque_number="130364410038", bank_name="HDFC BANK"))
    first.paid_amount = Decimal("2000.00")
    first.outstanding = first.total_amount - first.paid_amount
    db.commit()
    second_cycle = _cycle(client, manager["headers"], society.id, name="Nov 2026").json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{second_cycle}/generate-bills", headers=manager["headers"]).status_code == 200
    second = db.query(MaintenanceBill).filter_by(cycle_id=UUID(second_cycle), flat_id=flat1.id).one()
    _, text = _bill_pdf(db, second.id, layout=None)
    for expected in [
        "LAST RECEIPT", "Receipt No.: 10905", "Date : 28/09/2026",
        "Received with thanks from Asha Rao", "Tower A 101",
        "Rs. Two Thousand only.", "Rs. 2,000.00",
        "Vide Cheque 130364410038 HDFC BANK", "Subject to realisation of cheque",
        f"Towards Bill No. {first.invoice_number} Dated : {first.bill_date:%d-%b-%Y}",
        "For MB SOCIETY PDFL2",
    ]:
        assert expected in text, expected
    assert "within 7 days" not in text


def test_classic_layout_puts_each_owner_on_a_line_and_in_the_box(client, db):
    society, flat1, manager, bill, cycle_id = _classic(client, db, "pdfl3")
    bill.resident.full_name = "Mukesh B. Ashar & Meena M. Ashar"
    db.commit()
    db.expire_all()
    _, text = _bill_pdf(db, bill.id, layout=None)
    assert "Name : Mukesh B. Ashar Meena M. Ashar FLAT NO" in text


def test_classic_layout_in_the_bulk_print(client, db):
    from app.modules.billing.services.bill_pdf import generate_bills_pdf
    society, flat1, manager, bill, cycle_id = _classic(client, db, "pdfl4")
    svc = BillingService(db)
    bills = svc.list_cycle_bills(UUID(cycle_id))
    settings = svc.get_maintenance_settings(society.id)
    pdf = generate_bills_pdf([{"bill": b, "settings": settings, **svc._bill_print_context(b)} for b in bills],
                             title="t", author="a", compress=False)
    text = " ".join(_text(pdf).replace("|", " ").split())
    assert text.count("P a r t i c u l a r s") == len(bills) >= 2


# ── Classic layout, element by element ────────────────────────────────────────

def _classic_text(db, bill_id, **context):
    svc = BillingService(db)
    bill = svc.get_bill(bill_id)
    ctx = {**svc._bill_print_context(bill), **context}
    pdf = generate_maintenance_bill_pdf(bill, svc.get_maintenance_settings(bill.society_id), compress=False, **ctx)
    return " ".join(_text(pdf).replace("|", " ").split())


def test_classic_bill_prints_each_head_under_its_elements_name_and_adds_heads_of_one_element(client, db):
    society, flat1, manager, bill, cycle_id = _classic(client, db, "pdfe1")
    h = manager["headers"]
    # "Maintenance" and "Water" are charge heads; say they were made from these elements, and add a second head of the
    # Service Charges element, billed to the same flat
    db.add(InvoiceLineItem(bill_id=bill.id, charge_type=ChargeType.MAINTENANCE, description="Service top-up",
                           unit_rate=100, amount=100, total=100))
    db.commit()
    db.expire_all()
    text = _classic_text(db, bill.id, element_names={
        "Maintenance": "Service Charges", "Service top-up": "Service Charges", "Water": "Water Charges",
        "Festival Fund": "Festival Fund", "Legal Charges": "Legal Charges"})
    assert "Service Charges 2,600.00" in text                       # 2,500 + 100: two heads, one element, one line
    assert "Water Charges 300.00" in text
    assert "Festival Fund 0.00" in text and "Legal Charges 0.00" in text      # the society's other elements, none charged
    assert "Maintenance 2,500.00" not in text and "Service top-up" not in text


def test_the_elements_names_come_from_the_maintenance_elements_master(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "pdfe2")
    h = manager["headers"]
    elements = client.get(f"/api/v1/billing/elements/{society.id}", headers=h).json()
    water = next(e for e in elements if e["code"] == "water_charges")
    r = client.post("/api/v1/billing/charges", json={"society_id": str(society.id), "element_id": water["id"],
                                                     "name": "Tanker water", "default_amount": "150.00"}, headers=h)
    assert r.status_code == 201, r.text
    svc = BillingService(db)
    assert svc._element_names(society.id)["Tanker water"] == water["name"]
    assert svc._bill_print_context(svc.get_bill(db.query(MaintenanceBill).first().id))["element_names"]["Tanker water"] \
        == water["name"]


def test_area_and_mobile_rows_are_left_out_when_missing(client, db):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, "pdf9")
    bill_id = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one().id
    res = db.query(Resident).filter_by(flat_id=flat1.id, is_active=True).first()
    flat1.area_sqft, res.phone = None, None
    db.commit()
    _, text = _bill_pdf(db, bill_id)
    assert "Area sq ft" not in text and "Mobile No" not in text and "Flat No. : " in text
    res.email = None
    db.commit()
    _, text = _bill_pdf(db, bill_id)
    assert "Mail ID" not in text
    flat1.area_sqft, res.phone, res.email = 372, "9867859011", "a@b.com"
    db.commit()
    _, text = _bill_pdf(db, bill_id)
    assert "Area sq ft : 372" in text and "Mobile No : 9867859011" in text and "Mail ID : a@b.com" in text


def test_the_compact_letterhead_is_the_same_letterhead_in_less_height():
    """The printed duty and checklist sheets use the compact letterhead so a whole round fits on one page; the bills keep
    the full size. Same lines, centred, in a shorter band."""
    from reportlab.lib.units import mm
    from app.modules.billing.services.bill_pdf import society_header
    society = SimpleNamespace(name="Sample Heights CHS", registration_number="REG/123", pan_number="ABCDE1234F",
                              gst_number=None, address="Plot 4, Main Road", city="Pune", state="MH", pincode="411001")
    width = 186 * mm

    def height(compact):
        band = society_header(society, width, compact=compact)[0]
        return band.wrap(width, 1000)[1], len(band._cellvalues)

    full_height, full_lines = height(False)
    compact_height, compact_lines = height(True)
    assert compact_lines == full_lines == 3                    # name, Regn. No. | PAN, address: nothing dropped
    assert compact_height < full_height - 10                   # clearly shorter, not a rounding difference


def test_contingency_fund_prints_on_its_own_line(client, db):
    society, flat1, flat2, manager, resident, other = _rig(db, "pdfcf")
    h = manager["headers"]
    _charge(client, h, society.id, amount="2500.00")
    classify_head(db, client, h, society.id, _charge(client, h, society.id, name="Contingency Fund", amount="121.00",
                                                   charge_type="other"), "Reserve Fund")
    cycle_id = _cycle(client, h, society.id).json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    bill_id = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one().id
    _, text = _bill_pdf(db, bill_id)
    assert "1 Maintenance Charges 2,500.00" in text and "2 Contingency Fund 121.00" in text      # largest first
    assert "Other Charges 0.00" in text             # not lumped into Other Charges
    assert "Current Bill Amount 2,621.00" in text


# ── The boxed layout ──────────────────────────────────────────────────────────

def _boxed(client, db, tag, layout="boxed", **settings):
    society, flat1, flat2, manager, resident, other, cycle_id = _generated_cycle(client, db, tag)
    r = client.put(f"/api/v1/billing/maintenance-settings/{society.id}",
                   json={"bill_layout": layout, **settings}, headers=manager["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["bill_layout"] == layout
    client.post(f"/api/v1/billing/cycles/{cycle_id}/issue-all", headers=manager["headers"])
    bill = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one()
    return society, flat1, manager, bill


def test_boxed_layout_follows_the_reference_page(client, db):
    society, flat1, manager, bill = _boxed(
        client, db, "pdfx1", bank_name="Indian Bank", bank_account_number="8212833058", bank_ifsc="IDIB000D088",
        bank_account_name="MB Society pdfx1 CHS Ltd", interest_rate_pct="21", bill_notes="Area mentioned in the bill is carpet area")
    society.registration_number = "MUM/WRO/HSG/TC/16082/2021-22/2022"
    society.contact_email = "office@example.com"
    flat1.area_sqft = 600
    db.commit()
    db.expire_all()
    bill, text = _bill_pdf(db, bill.id, layout=None)
    # The cycle runs from today, so on the 1st of a long month it starts and ends in the same month.
    start, end = bill.cycle.cycle_start, bill.cycle.cycle_end
    period = (f"For {start:%B %Y}" if (start.year, start.month) == (end.year, end.month)
              else f"From {start:%B %Y} to {end:%B %Y}")
    for expected in [
        "MB SOCIETY PDFX1", "Regn. No. MUM/WRO/HSG/TC/16082/2021-22/2022",   # the society letterhead (band, red rule)
        "Maintenance Bill / Tax Invoice",                                      # the title under it
        "To,", "Tower A 101 Asha Rao", "Flat No. : Tower A 101",
        f"Bill No. : {bill.invoice_number}", "Area (SqFt.) : 600", f"Date : {bill.bill_date.day}-{bill.bill_date:%b-%y}",
        f"Due Date : {bill.due_date.day}-{bill.due_date:%b-%y}", "Billing Period :",
        "Sr. No. P A R T I C U L A R S Amount (INR)",
        "1 Maintenance 2,500.00 2 Water 300.00",          # the heads as named, numbered, only those charged
        "Total 2,854.00", "Grand Total Rs. 2,854.00",
        "Amount In Words : INR Two Thousand Eight Hundred Fifty Four Only.",
        f"Note : Maintenance Charges {period}", "Company's Bank Details", "Bank Name : Indian Bank",
        "A/c No. : 8212833058", "IFS Code : IDIB000D088",
        "Terms & Conditions :", "1. PLEASE PAY BY A/C PAYEE CHEQUE ONLY IN FAVOUR OF - MB SOCIETY PDFX1 CHS LTD",
        "2. INTEREST WILL BE CHARGED @ 21% P.A. ON OUTSTANDING MAINTENANCE",
        "3. AREA MENTIONED IN THE BILL IS CARPET AREA",
        "This is a Computer Generated Invoice. No Need for Signature",
    ]:
        assert expected in text, expected
    assert "Festival Fund" not in text and "Legal Charges" not in text      # heads not charged are left out
    assert "R E C E I P T" not in text                                      # the flat's first bill: nothing to receipt


def test_boxed_layout_prints_the_last_receipt(client, db):
    society, flat1, manager, first = _boxed(client, db, "pdfx2")
    db.add(PaymentReceipt(society_id=society.id, bill_id=first.id, flat_id=flat1.id, receipt_number="1",
                          payment_date=date(2026, 4, 10), amount=Decimal("2000.00"),
                          payment_mode=PaymentMode.CHEQUE, cheque_number="531615", bank_name="The Greater Bombay Co-Op Bank"))
    first.paid_amount = Decimal("2000.00")
    first.outstanding = first.total_amount - first.paid_amount
    db.commit()
    second_cycle = _cycle(client, manager["headers"], society.id, name="Nov 2026").json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{second_cycle}/generate-bills", headers=manager["headers"]).status_code == 200
    second = db.query(MaintenanceBill).filter_by(cycle_id=UUID(second_cycle), flat_id=flat1.id).one()
    _, text = _bill_pdf(db, second.id, layout=None)
    for expected in [
        "L A S T R E C E I P T", "Receipt No. : 1", "Receipt Date : 10-4-2026",
        "Received with thanks From Tower A 101 Asha Rao Unit No. : Tower A 101 Sum of Rs. 2,000.00 ( Two Thousand Only )",
        "By Cheque No. 531615 Dated 10-Apr-26 Drawn on The Greater Bombay Co-Op Bank",
        f"Against Ref No Bill /{first.invoice_number}", "Total Receipt : 2,000.00", "Subject to realization of Cheque",
    ]:
        assert expected in text, expected


def test_boxed_layout_in_the_bulk_print(client, db):
    from app.modules.billing.services.bill_pdf import generate_bills_pdf
    society, flat1, manager, bill = _boxed(client, db, "pdfx3")
    svc = BillingService(db)
    bills = svc.list_cycle_bills(bill.cycle_id)
    settings = svc.get_maintenance_settings(society.id)
    pdf = generate_bills_pdf([{"bill": b, "settings": settings, **svc._bill_print_context(b)} for b in bills],
                             title="t", author="a", compress=False)
    text = " ".join(_text(pdf).replace("|", " ").split())
    assert text.count("P A R T I C U L A R S") == len(bills) >= 2


def test_boxed_plain_header_is_the_original_letterhead_over_the_same_body(client, db):
    society, flat1, manager, bill = _boxed(client, db, "pdfx4", layout="boxed_plain",
                                           bank_name="Indian Bank", bank_account_number="8212833058")
    society.registration_number = "MUM/WRO/HSG/TC/16082/2021-22/2022"
    society.contact_email = "office@example.com"
    society.address, society.city, society.pincode = "Road No.7, Daulat Nagar", "Mumbai", "400066"
    db.commit()
    db.expire_all()
    _, text = _bill_pdf(db, bill.id, layout=None)
    for expected in [
        "MB SOCIETY PDFX4", "ROAD NO.7, DAULAT NAGAR, MUMBAI, MAHARASHTRA 400066 , E-Mail : office@example.com",
        "Registration No. : MUM/WRO/HSG/TC/16082/2021-22/2022",
        "To,", "Sr. No. P A R T I C U L A R S Amount (INR)", "Grand Total Rs.", "Amount In Words : INR",
        "Company's Bank Details", "Terms & Conditions :", "This is a Computer Generated Invoice. No Need for Signature",
    ]:
        assert expected in text, expected
    assert "Maintenance Bill" not in text and "Regn. No." not in text     # no grey-band title, no band wording
    # the other Boxed keeps its band letterhead and title
    _, band = _bill_pdf(db, bill.id, layout="boxed")
    assert "Regn. No. MUM/WRO/HSG/TC/16082/2021-22/2022" in band and "Maintenance Bill" in band
    assert "E-Mail :" not in band


def test_boxed_lists_the_particulars_in_the_element_lists_order(client, db):
    society, flat1, flat2, manager, resident, other = _rig(db, "pdfx5")
    h = manager["headers"]
    elements = {e["code"]: e["id"] for e in client.get(f"/api/v1/billing/elements/{society.id}", headers=h).json()}
    # the amenities head is made first, so its line comes first on the bill unless the element list's order is used
    for name, code in [("Clubhouse fee", "amenities"), ("Monthly service", "service_charges")]:
        r = client.post("/api/v1/billing/charges", json={
            "society_id": str(society.id), "element_id": elements[code], "name": name, "default_amount": "100.00"},
            headers=h)
        assert r.status_code == 201, r.text
    assert client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={"bill_layout": "boxed"},
                      headers=h).status_code == 200
    cycle_id = _cycle(client, h, society.id).json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    bill_id = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one().id
    _, text = _bill_pdf(db, bill_id, layout=None)
    # Service Charges comes before Amenities in the society's element list, so before it on the bill
    assert text.index("Service Charges") < text.index("Amenities")

    # and the order given is what is used: reversed, the lines reverse
    svc = BillingService(db)
    bill = svc.get_bill(bill_id)
    ctx = svc._bill_print_context(bill)
    assert ctx["element_order"]["Monthly service"] < ctx["element_order"]["Clubhouse fee"]
    flipped = {**ctx, "element_order": {k: -v for k, v in ctx["element_order"].items()}}
    pdf = generate_maintenance_bill_pdf(bill, svc.get_maintenance_settings(bill.society_id), compress=False, **flipped)
    reversed_text = " ".join(_text(pdf).replace("|", " ").split())
    assert reversed_text.index("Amenities") < reversed_text.index("Service Charges")


def test_boxed_keeps_the_last_receipt_on_later_bills(client, db):
    society, flat1, manager, first = _boxed(client, db, "pdfx6")
    h = manager["headers"]
    db.add(PaymentReceipt(society_id=society.id, bill_id=first.id, flat_id=flat1.id, receipt_number="77",
                          payment_date=date(2026, 4, 10), amount=Decimal("1000.00"),
                          payment_mode=PaymentMode.CHEQUE, cheque_number="531615", bank_name="Greater Bombay Bank"))
    first.paid_amount = Decimal("1000.00")
    first.outstanding = first.total_amount - first.paid_amount
    db.commit()
    # a full set of heads, as a society's register has, then a second bill (nothing paid against it) and a third:
    # the third's previous bill has no payment
    for i in range(7):
        _charge(client, h, society.id, name=f"Register head {i + 1}", amount="100.00")
    for name in ("Second", "Third"):
        cycle_id = _cycle(client, h, society.id, name=name).json()["id"]
        assert client.post(f"/api/v1/billing/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    third = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one()
    _, text = _bill_pdf(db, third.id, layout=None)
    for expected in [
        "L A S T R E C E I P T", "Receipt No. : 77", "Receipt Date : 10-4-2026", "Sum of Rs. 1,000.00",
        "By Cheque No. 531615 Dated 10-Apr-26 Drawn on Greater Bombay Bank",
        f"Against Ref No Bill /{first.invoice_number}", "Subject to realization of Cheque",
    ]:
        assert expected in text, expected
    # arrears, interest and the last receipt on the bill still print on one page
    import json
    third.interest_working = json.dumps([{"bill": first.invoice_number, "principal": "1000.00", "from": "2026-05-15",
                                          "to": "2026-11-17", "days": 186, "rate": "21.00", "interest": "107.00"}])
    third.penalty_amount = Decimal("107.00")
    third.discount_amount, third.round_off = Decimal("10.00"), Decimal("0.40")
    db.commit()
    svc = BillingService(db)
    bill = svc.get_bill(third.id)
    assert bill.previous_dues and bill.interest_working                       # the crowded case this guards
    ctx = {**svc._bill_print_context(bill), "accumulated_interest": Decimal("500.00")}
    pdf = generate_maintenance_bill_pdf(bill, svc.get_maintenance_settings(bill.society_id), compress=False, **ctx)
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 1
    # a flat that has paid nothing has no last receipt
    _, none_text = _bill_pdf(db, db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=_other_flat_id(db, flat1)).one().id, layout=None)
    assert "R E C E I P T" not in none_text


def _other_flat_id(db, flat):
    from app.models.flat import Flat
    return db.query(Flat).filter(Flat.wing_id == flat.wing_id, Flat.id != flat.id).first().id


@pytest.mark.parametrize("layout", ["standard", "classic", "boxed"])
def test_the_last_receipt_is_the_latest_payment_not_an_older_one_set_off(client, db, layout):
    """An old advance being adjusted against the previous bill is not the last receipt: the newest payment is, in full."""
    society, flat1, manager, first = _boxed(client, db, f"pdfadj{layout}")
    h = manager["headers"]
    old = OnlinePaymentSubmission(
        society_id=society.id, flat_id=flat1.id, receipt_number="501", payment_date=date(2026, 1, 5),
        amount=Decimal("9000.00"), payment_mode=PaymentMode.CASH)
    db.add(old)
    db.flush()
    db.add(PaymentAllocation(society_id=society.id, flat_id=flat1.id, payment_id=old.id, bill_id=first.id,
                             amount=Decimal("1500.00")))
    db.add(OnlinePaymentSubmission(
        society_id=society.id, flat_id=flat1.id, receipt_number="502", payment_date=date(2026, 3, 20),
        amount=Decimal("700.00"), payment_mode=PaymentMode.CASH))
    db.commit()
    second_cycle = _cycle(client, h, society.id, name="Nov 2026").json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{second_cycle}/generate-bills", headers=h).status_code == 200
    second = db.query(MaintenanceBill).filter_by(cycle_id=UUID(second_cycle), flat_id=flat1.id).one()
    _, text = _bill_pdf(db, second.id, layout=layout)
    # What is left of the old advance is listed on its own, as the advance this bill will use; the last receipt, printed
    # after it, is the newest payment alone.
    heading = {"standard": "Last Receipt", "classic": "LAST RECEIPT", "boxed": "L A S T"}[layout]
    before, receipt = text.split(heading, 1)
    assert "Advance to be adjusted when this bill is issued" in before
    assert "502" in receipt and "700.00" in receipt
    for printed in ("501", "1,500.00", "9,000.00"):
        assert printed not in receipt, printed


def test_boxed_particulars_can_be_ordered_by_amount_highest_first(client, db):
    society, flat1, flat2, manager, resident, other = _rig(db, "pdfx7")
    h = manager["headers"]
    s = client.get(f"/api/v1/billing/maintenance-settings/{society.id}", headers=h).json()
    assert s["particulars_order"] == "amount"                                # the default: largest amount first
    assert client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={"particulars_order": "random"},
                      headers=h).status_code == 422
    elements = {e["code"]: e["id"] for e in client.get(f"/api/v1/billing/elements/{society.id}", headers=h).json()}
    # Service Charges is first in the element list but the smaller amount; Amenities is later and the larger
    for name, code, amount in [("Monthly service", "service_charges", "100.00"), ("Clubhouse fee", "amenities", "300.00")]:
        r = client.post("/api/v1/billing/charges", json={
            "society_id": str(society.id), "element_id": elements[code], "name": name, "default_amount": amount},
            headers=h)
        assert r.status_code == 201, r.text
    assert client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={"bill_layout": "boxed"},
                      headers=h).status_code == 200
    cycle_id = _cycle(client, h, society.id).json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    bill_id = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one().id

    _, by_amount = _bill_pdf(db, bill_id, layout=None)
    assert by_amount.index("Amenities") < by_amount.index("Service Charges")     # 300.00 before 100.00
    assert "1 Amenities" in by_amount and "2 Service Charges" in by_amount       # and numbered in that order

    # a society can still choose the element list's order
    r = client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={"particulars_order": "elements"},
                   headers=h)
    assert r.status_code == 200 and r.json()["particulars_order"] == "elements"
    db.expire_all()
    _, by_elements = _bill_pdf(db, bill_id, layout=None)
    assert by_elements.index("Service Charges") < by_elements.index("Amenities")


def test_adda_layout_lists_each_element_with_how_its_amount_came_about(client, db):
    society, flat1, flat2, manager, resident, other = _rig(db, "pdfad")
    society.registration_number, society.pan_number = "MUM/WR/N/HSG/TC/15759/2018-19/2018", "AAAEAN8498C"
    society.address, society.city, society.pincode = "NL Complex, Dahisar East", "Mumbai", "400068"
    flat1.area_sqft = 702
    db.commit()
    h = manager["headers"]
    _charge(client, h, society.id, name="Service Charges", amount="4100.00")
    classify_head(db, client, h, society.id, _charge(client, h, society.id, name="Repair Fund", amount="0.80",
                                                   basis="per_sqft"), "Repairs & Maintenance Fund")
    classify_head(db, client, h, society.id, _charge(client, h, society.id, name="Festival Fund", amount="215.00",
                                                   charge_type="other"), "Other Charges Recovered")
    r = client.put(f"/api/v1/billing/maintenance-settings/{society.id}", json={
        "bill_layout": "adda", "bank_account_name": "PDFAD CHS LTD", "bank_name": "Indian Bank",
        "bank_account_number": "50480394617", "bank_ifsc": "IDIB000D507",
        "bill_notes": "Mail the NEFT details to the office."}, headers=h)
    assert r.status_code == 200 and r.json()["bill_layout"] == "adda", r.text
    cycle_id = _cycle(client, h, society.id).json()["id"]
    assert client.post(f"/api/v1/billing/cycles/{cycle_id}/generate-bills", headers=h).status_code == 200
    bill_id = db.query(MaintenanceBill).filter_by(cycle_id=UUID(cycle_id), flat_id=flat1.id).one().id
    bill, text = _bill_pdf(db, bill_id, layout=None)
    for expected in [
        "INVOICE", "MB Society pdfad", "Society Reg No : MUM/WR/N/HSG/TC/15759/2018-19/2018 PAN : AAAEAN8498C",
        "Unit : Tower A 101", "Kind Attn. : Asha Rao", f"Invoice No : {bill.invoice_number}", "Invoice Period :",
        "Accounts Rate/Comments Amount", "Current Total", "Payable",
        "For payment through NEFT/RTGS or UPI", "Account Name: PDFAD CHS LTD", "Account Number: 50480394617",
        "IFSC Code: IDIB000D507", "Bank Name: Indian Bank", "Mail the NEFT details to the office.",
        "Electronically Generated, does not require Signature.",
    ]:
        assert expected in text, expected
    assert "/month x" in text                                    # a fixed element: Rs.4,100.00 a month times the months
    assert "702 Sq.ft x Rs." in text and "per Sq.ft/month x" in text      # an element worked out on the flat's area
    # the other applications' wording is not copied
    assert "ADDA" not in text and "COVID" not in text and "Pay Now" not in text
    # largest amount first, as on the other layouts
    assert text.index("Service Charges") < text.index("Repair Fund") < text.index("Festival Fund")   # 4,100 / 561.60 / 215
