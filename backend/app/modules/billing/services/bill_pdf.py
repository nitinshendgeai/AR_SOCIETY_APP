"""A4 PDF for a MaintenanceBill, in the layout housing societies in
Mumbai commonly send (Maharashtra model bye-laws: charges under the heads of
bye-laws 65-67, arrears and interest on arrears shown on the bill):

- a grey letterhead band (society name, Regn. No., address, GSTIN/PAN) over
  a red rule, then "Maintenance Bill";
- a box with the member's name, flat, area, mobile and e-mail on the left,
  and bill no., bill date, due date and bill period on the right;
- the heads table (No / Head / Amount). The society's monthly running
  expenses (service charges, common electricity, lift, security,
  housekeeping, insurance, …) are shown together as one head, "Maintenance
  Charges"; Water has its own head, "Water Charges" (non-occupancy charges
  are worked out on the service charges, so what is water is kept apart);
  the funds and levies the bye-laws keep separate have their own
  heads (Sinking Fund, Repair & Maintenance Fund, Property Tax, Non
  Occupancy, Parking, Cheque Bounce, In & Out, Other) and print 0.00 when
  not charged;
- Current Bill Amount, Arrears/Advances, Current Interest/Late Fees,
  Previous Interest/Late Fees and the Total Maintenance Payable Amount;
- Notes: how to pay by NEFT (beneficiary, account, IFSC, bank), interest on
  late payment, dues subject to audit, the society's
  own notes;
- "This is a Computer Generated bill, hence no signature is required.";
- the flat's last receipt (its most recent payment, in full), as a short table
  (the receipt itself is a separate document — receipt_pdf).

Amounts print as "Rs." — the standard PDF fonts have no rupee glyph.
"""
import json
import re
from datetime import date
from decimal import Decimal
from io import BytesIO
from typing import Dict, List, Optional

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable, KeepInFrame, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)
from xml.sax.saxutils import escape

from app.modules.billing.services.maintenance_calculator import calendar_months
from app.modules.billing.models.billing import (
    ChargeType, MaintenanceBill, MaintenanceSettings, PaymentMode, ReconciliationStatus,
)

INK = colors.HexColor("#111111")
MUTED = colors.HexColor("#555555")
FRAME = colors.HexColor("#8A8A8A")
RULE = colors.HexColor("#9CA3AF")
BAND = colors.HexColor("#D9D9D9")
RED = colors.HexColor("#C0474B")
ACCENT = colors.HexColor("#0B4A8B")
ZERO = Decimal("0")

_base = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=11.5, textColor=INK)
S = {
    "society": ParagraphStyle("society", parent=_base, fontName="Helvetica-Bold", fontSize=15, leading=19,
                              alignment=TA_CENTER),
    "society_name": ParagraphStyle("society_name", parent=_base, fontName="Helvetica-Bold", fontSize=18, leading=23,
                                   alignment=TA_CENTER, textColor=ACCENT),
    "society_name_compact": ParagraphStyle("society_name_compact", parent=_base, fontName="Helvetica-Bold", fontSize=14,
                                           leading=17, alignment=TA_CENTER, textColor=ACCENT),
    "centre": ParagraphStyle("centre", parent=_base, fontSize=9, leading=12, alignment=TA_CENTER),
    "centre_b": ParagraphStyle("centre_b", parent=_base, fontName="Helvetica-Bold", fontSize=9.5, leading=13,
                               alignment=TA_CENTER),
    "centre_small": ParagraphStyle("centre_small", parent=_base, fontSize=8, alignment=TA_CENTER, textColor=MUTED),
    "title": ParagraphStyle("title", parent=_base, fontName="Helvetica-Bold", fontSize=13, leading=16,
                            alignment=TA_CENTER),
    "cell": _base,
    "cell_b": ParagraphStyle("cell_b", parent=_base, fontName="Helvetica-Bold"),
    "cell_r": ParagraphStyle("cell_r", parent=_base, alignment=TA_RIGHT),
    "cell_rb": ParagraphStyle("cell_rb", parent=_base, fontName="Helvetica-Bold", alignment=TA_RIGHT),
    "cell_c": ParagraphStyle("cell_c", parent=_base, alignment=TA_CENTER),
    "cell_cb": ParagraphStyle("cell_cb", parent=_base, fontName="Helvetica-Bold", alignment=TA_CENTER),
    "tab": ParagraphStyle("tab", parent=_base, fontSize=11, leading=13, alignment=TA_CENTER),
    "note": ParagraphStyle("note", parent=_base, fontSize=8.8, leading=12),
    "small": ParagraphStyle("small", parent=_base, fontSize=7.5, leading=9.5, textColor=MUTED),
    "small_r": ParagraphStyle("small_r", parent=_base, fontSize=7.5, leading=9.5, alignment=TA_RIGHT),
    "sign": ParagraphStyle("sign", parent=_base, fontSize=8, alignment=TA_CENTER),
    "foot": ParagraphStyle("foot", parent=_base, fontSize=8, alignment=TA_CENTER),
    "rc": ParagraphStyle("rc", parent=_base, fontSize=8, leading=10),
    "rc_b": ParagraphStyle("rc_b", parent=_base, fontName="Helvetica-Bold", fontSize=8, leading=10),
    "rc_r": ParagraphStyle("rc_r", parent=_base, fontSize=8, leading=10, alignment=TA_RIGHT),
}

MODE_LABEL = {
    PaymentMode.CASH: "Cash", PaymentMode.CHEQUE: "Cheque", PaymentMode.UPI: "UPI",
    PaymentMode.NEFT: "NEFT", PaymentMode.RTGS: "RTGS", PaymentMode.BANK_TRANSFER: "Bank Transfer",
    PaymentMode.ONLINE_GATEWAY: "Online",
}

# ── Bill heads ────────────────────────────────────────────────────────────────
# The heads printed on every bill, in order. Lines are grouped into them by
# bill_head(); heads with nothing charged print 0.00.
MAINTENANCE = "Maintenance Charges"
WATER = "Water Charges"
BILL_HEADS = [
    MAINTENANCE, WATER, "Sinking Fund", "Repair & Maintenance Fund", "Contingency Fund", "Property Tax",
    "Non Occupancy Charges", "Parking Charges", "Cheque Bounce Charges", "In & Out Charges",
    "Other Charges",
]
# Standard elements that are the society's monthly running expenses — shown
# together as "Maintenance Charges" (water is not among them: it has its own head).
MONTHLY_EXPENSE_ELEMENTS = {
    "service_charges", "common_electricity", "lift_maintenance", "security",
    "housekeeping", "insurance", "lease_rent_na_tax", "education_fund", "amenities",
}
_MONTHLY_EXPENSE_TYPES = {ChargeType.MAINTENANCE, ChargeType.AMENITIES}


def bill_head(line, element_code: Optional[str] = None) -> str:
    """The bill head a line is shown under. `element_code`: the standard
    element the line's charge head was created from, if any.

    A head in one of the society's own categories is shown under that category's name."""
    config = getattr(line, "charge_config", None)
    own = getattr(config, "custom_category", None)
    if own is not None:
        return own.name
    desc = (line.description or "").lower()
    if element_code == "property_tax" or "property tax" in desc or "municipal tax" in desc:
        return "Property Tax"
    if line.charge_type == ChargeType.SINKING_FUND or element_code == "sinking_fund":
        return "Sinking Fund"
    if line.charge_type == ChargeType.REPAIR_FUND or element_code == "repair_fund":
        return "Repair & Maintenance Fund"
    if element_code == "contingency_fund" or "contingency fund" in desc:
        return "Contingency Fund"
    if "non-occupancy" in desc or "non occupancy" in desc:
        return "Non Occupancy Charges"
    if line.charge_type == ChargeType.PARKING or element_code == "parking":
        return "Parking Charges"
    if "cheque" in desc and ("bounce" in desc or "return" in desc or "dishonour" in desc):
        return "Cheque Bounce Charges"
    if "in & out" in desc or "in and out" in desc or "shifting" in desc:
        return "In & Out Charges"
    if element_code == "water_charges" or (element_code is None and line.charge_type == ChargeType.WATER):
        return WATER
    # A head of type Maintenance (or Amenities) counts whichever element it was made from, a society's own included.
    if element_code in MONTHLY_EXPENSE_ELEMENTS or line.charge_type in _MONTHLY_EXPENSE_TYPES:
        return MAINTENANCE
    return "Other Charges"


# GST on a member's maintenance contribution: services of a membership organisation (SAC 999598), supplied where the
# society's property stands, so within one state — CGST and SGST in equal halves.
GST_SAC = "999598"


def gst_details(society) -> List[tuple]:
    """The SAC Code and Place of Supply rows of a tax invoice: the state is the society's, with the state code (the
    first two digits of its GSTIN) when there is one."""
    state = (society.state or "").strip() if society else ""
    code = (society.gst_number or "").strip()[:2] if society and society.gst_number else ""
    code = code if code.isdigit() else ""
    place = f"{state} ({code})" if state and code else (state or (f"State code {code}" if code else ""))
    return [("SAC Code", GST_SAC)] + ([("Place of Supply", place)] if place else [])


def gst_rows(lines) -> List[tuple]:
    """The tax rows of the heads table: 'CGST @ 9%' and 'SGST @ 9%' (each half of the tax, together exactly the tax)."""
    tax = sum((Decimal(li.tax_amount) for li in lines), ZERO)
    rates = {li.tax_percent.normalize() for li in lines if li.tax_amount}
    half = (tax / 2).quantize(Decimal("0.01"))
    if len(rates) == 1:
        each = f"{next(iter(rates)) / 2:f}%"
        return [(f"CGST @ {each}", half), (f"SGST @ {each}", tax - half)]
    return [("CGST", half), ("SGST", tax - half)]


def bill_summary(bill: MaintenanceBill, element_codes: Optional[Dict[str, str]] = None,
                 accumulated_interest=None, advance=None) -> dict:
    """The bill as the printed Maintenance Bill's table gives it, for the app's bill screen: the heads that are
    charged (largest first, then the GST rows), the Current Bill Amount, the summary rows and the payable total."""
    element_codes = element_codes or {}
    gst_charged = (bill.tax_amount or 0) > 0
    lines = [li for li in bill.line_items if not _is_interest(li)]
    amount_of = (lambda li: li.amount) if gst_charged else (lambda li: li.total)
    by_head: Dict[str, Decimal] = {}
    for li in lines:
        head = bill_head(li, element_codes.get(li.description))
        by_head[head] = by_head.get(head, ZERO) + Decimal(amount_of(li))
    heads = sorted(((h, a) for h, a in by_head.items() if a), key=lambda kv: -kv[1])
    if gst_charged:
        heads += gst_rows(lines)

    current = sum((Decimal(li.total) for li in lines), ZERO)
    current_interest = (sum((Decimal(li.total) for li in bill.line_items if _is_interest(li)), ZERO)
                        + Decimal(bill.penalty_amount or 0))
    arrears_total = Decimal(bill.previous_dues or 0)
    prev_interest = min(max(Decimal(accumulated_interest or 0), ZERO), max(arrears_total, ZERO))
    arrears = arrears_total - prev_interest
    discount = Decimal(bill.discount_amount or 0)
    round_off = Decimal(bill.round_off or 0)
    payable = current + arrears + current_interest + prev_interest - discount + round_off - (
        advance.amount if advance else ZERO)
    rows = [*arrears_rows("Arrears/Advances", arrears, advance), ("Current Interest/ Late Fees", current_interest),
            ("Previous Interest/ Late Fees", prev_interest)]
    if discount:
        rows.append(("Less: Discount", -discount))
    if round_off:
        rows.append(("Round off", round_off))
    return {
        "heads": [{"name": n, "amount": str(a)} for n, a in heads],
        "current_bill_amount": str(current),
        "rows": [{"label": label, "amount": str(a)} for label, a in rows],
        "payable": str(payable),
    }


# ── Advance adjusted ──
def arrears_rows(label: str, arrears: Decimal, advance) -> List[tuple]:
    """The Arrears/Advances row(s). With no arrears the row shows the advance, as a minus figure; with both, the advance
    gets its own line under the arrears so neither hides the other."""
    taken = advance.amount if advance else ZERO
    credits = [(text, -amount) for text, amount in (advance.credits if advance else ())]
    taken += sum((amount for _t, amount in credits), ZERO)          # what is left is the advance's own part
    if not taken:
        return [(label, arrears), *credits]
    if not arrears:
        return [(label, -taken), *credits]
    return [(label, arrears), ("Less: Advance adjusted", -taken), *credits]


ADVANCE_BILLS_SHOWN = 12     # a long-running advance totals its earlier bills on one line, to keep the bill short


def advance_table(advance, width) -> Table:
    """Each receipt the advance on this bill came from: the bills it has been adjusted in, their total and what is
    left."""
    title = ("Advance to be adjusted when this bill is issued" if advance.projected
             else "Advance adjusted in this bill")
    rows, spans, bold = [[_p(title, "cell_cb"), "", "", ""]], [0], []

    def full(text, style="rc_b"):
        spans.append(len(rows))
        rows.append([_p(text, style), "", "", ""])

    def total(text, amount):
        bold.append(len(rows))
        rows.append([_p(text, "rc_b"), "", "", _p(_inr(amount), "rc_r")])

    for r in advance.rows:
        if r.received is None:                       # money paid to the developer: no receipt of the society's
            total(r.reference, r.adjusted)
            continue
        full(f"Advance {escape(r.reference)}, dated {r.paid_on.strftime('%d-%b-%y')}, received Rs. {_inr(r.received)}")
        rows.append([_p("Bill No.", "rc_b"), _p("Bill Cycle", "rc_b"), _p("Bill Amount", "rc_b"),
                     _p("Adjusted", "rc_b")])
        earlier, shown = r.bills[:-ADVANCE_BILLS_SHOWN], r.bills[-ADVANCE_BILLS_SHOWN:]
        if earlier:
            rows.append([_p(f"Earlier {len(earlier)} bills", "rc"), "", "",
                         _p(_inr(sum((b.amount for b in earlier), ZERO)), "rc_r")])
        rows += [[_p(escape(b.invoice_number) + (" (this bill)" if b.this_bill else ""), "rc"),
                  _p(escape(b.cycle or b.month), "rc"), _p("" if b.total is None else _inr(b.total), "rc_r"),
                  _p(_inr(b.amount), "rc_r")] for b in shown]
        total(f"Total: {len(r.bills)} {'bill' if len(r.bills) == 1 else 'bills'}",
              sum((b.amount for b in r.bills), ZERO))
        total("Advance Balance", r.balance)
    t = Table(rows, colWidths=[width * 0.34, width * 0.32, width * 0.17, width * 0.17], repeatRows=1)
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.8, RULE), ("INNERGRID", (0, 1), (-1, -1), 0.6, RULE),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, RULE), *[("SPAN", (0, i), (-1, i)) for i in spans],
        *[("SPAN", (0, i), (2, i)) for i in bold],
        *[("BACKGROUND", (0, i), (-1, i), BAND) for i in bold], ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return t


# ── Formatting helpers ────────────────────────────────────────────────────────

def _inr(v) -> str:
    """Indian digit grouping: 1234567.8 → '12,34,567.80'."""
    v = Decimal(v or 0).quantize(Decimal("0.01"))
    sign = "-" if v < 0 else ""
    whole, frac = f"{abs(v):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{whole}.{frac}"


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
         "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen",
         "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _below_1000(n: int) -> str:
    words = []
    if n >= 100:
        words.append(f"{_ONES[n // 100]} Hundred")
        n %= 100
    if n >= 20:
        words.append(_TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else ""))
    elif n:
        words.append(_ONES[n])
    return " ".join(words)


def _indian_words(n: int) -> str:
    if n == 0:
        return "Zero"
    parts = []
    for size, name in ((10**7, "Crore"), (10**5, "Lakh"), (1000, "Thousand")):
        if n >= size:
            parts.append(f"{_indian_words(n // size) if size == 10**7 else _below_1000(n // size)} {name}")
            n %= size
    if n:
        parts.append(_below_1000(n))
    return " ".join(parts)


def _split(v) -> tuple:
    v = abs(Decimal(v or 0)).quantize(Decimal("0.01"))
    return int(v), int((v - int(v)) * 100)


def amount_in_words(v) -> str:
    """Rs. 6,815.46 → 'Rupees Six Thousand Eight Hundred Fifteen and Paise Forty Six Only'."""
    rupees, paise = _split(v)
    words = f"Rupees {_indian_words(rupees)}"
    if paise:
        words += f" and Paise {_indian_words(paise)}"
    return words + " Only"


def rs_in_words(v) -> str:
    """The bill's style: 3155 → 'Rs. Three Thousand One Hundred Fifty Five only.'"""
    rupees, paise = _split(v)
    words = f"Rs. {_indian_words(rupees)}"
    if paise:
        words += f" and Paise {_indian_words(paise)}"
    return words + " only."


def _d(value: Optional[date]) -> str:
    return value.strftime("%d/%m/%Y") if value else "-"


def _dm(value: Optional[date]) -> str:
    """01-May-2026, as dates read on the bill."""
    return value.strftime("%d-%b-%Y") if value else "-"


def _p(text, style="cell") -> Paragraph:
    return Paragraph(escape(str(text)) if text is not None else "", S[style])


def member(flat, resident=None):
    """The member a bill or receipt is addressed to: the given resident, else
    the flat's primary owner, else any active resident of the flat."""
    if resident:
        return resident
    residents = [r for r in (flat.residents if flat else []) if r.is_active]
    residents.sort(key=lambda r: (not r.is_primary, r.resident_type.value not in ("owner", "co_owner")))
    return residents[0] if residents else None


def member_name(flat, resident=None) -> str:
    m = member(flat, resident)
    return m.full_name if m else "-"


_JOINERS = re.compile(r"\s+(?:&|and)\s+", re.IGNORECASE)


def member_names(flat, resident=None) -> List[str]:
    """The names a bill is addressed to, one per owner: the resident it was raised to first, then the flat's other
    active owners and co-owners (the primary first). A tenant's or family member's bill carries only that person. A name
    entered as "A & B" or "A and B" is two people and is split, so each prints on its own line."""
    def is_owner(r) -> bool:
        return r.resident_type.value in ("owner", "co_owner")

    owners = [r for r in (flat.residents if flat else []) if r.is_active and is_owner(r)]
    owners.sort(key=lambda r: not r.is_primary)
    if resident is not None:
        people = [resident] + [r for r in owners if r is not resident and r.id != resident.id] if is_owner(resident) \
            else [resident]
    else:
        first = member(flat)
        people = owners or ([first] if first else [])
    names: List[str] = []
    for person in people:
        for part in _JOINERS.split(person.full_name or ""):
            part = " ".join(part.split())
            if part and part.lower() not in (n.lower() for n in names):
                names.append(part)
    return names or ["-"]


def flat_label(flat) -> str:
    """'B 304' — wing and flat number."""
    if not flat:
        return "-"
    return f"{flat.wing.name} {flat.flat_number}" if flat.wing else flat.flat_number


def _bill_month(bill: MaintenanceBill) -> str:
    """'Bill for the Month of Aug-2026' — or the period, for a bill covering
    more than one month."""
    cycle = bill.cycle
    start, end = (cycle.cycle_start, cycle.cycle_end) if cycle else (bill.bill_date, bill.bill_date)
    if bill.period_start and bill.period_end:                    # the days actually charged for
        start, end = bill.period_start, bill.period_end
    if (start.year, start.month) == (end.year, end.month):
        return f"Bill for the Month of {start.strftime('%b-%Y')}"
    return f"Bill for the Period {start.strftime('%b-%Y')} to {end.strftime('%b-%Y')}"


def _is_interest(li) -> bool:
    return li.charge_type == ChargeType.PENALTY


def society_header(society, width, compact: bool = False) -> List:
    """The letterhead, every line centred on a grey band over a red rule:
    the society's name, then Regn. No. and PAN (and GSTIN, on a tax
    invoice), then the address.

    `compact` is the same letterhead in a tighter size, for the printed duty and checklist sheets, which have to fit a
    whole round on one page (the bills keep the full size)."""
    name = society.name if society else "Society"
    rows = [[Paragraph(escape(name.upper()), S["society_name_compact" if compact else "society_name"])]]
    ids = []
    if society and society.registration_number:
        ids.append(f"Regn. No. {escape(society.registration_number)}")
    if society and society.pan_number:
        ids.append(f"PAN: {escape(society.pan_number)}")
    if society and society.gst_number:
        ids.append(f"GSTIN: {escape(society.gst_number)}")
    if ids:
        rows.append([Paragraph("&nbsp;&nbsp;|&nbsp;&nbsp;".join(ids), S["centre_b"])])
    address = ", ".join(x for x in [
        (society.address or "").strip() if society else "", society.city if society else None,
        society.state if society else None] if x)
    if society and society.pincode:
        address = f"{address} {society.pincode}".strip()
    if address:
        rows.append([Paragraph(escape(address.upper()), S["centre"])])
    outer, gap = (6, 1) if compact else (12, 3)
    band = Table(rows, colWidths=[width])
    band.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), BAND),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, 0), outer), ("BOTTOMPADDING", (0, -1), (-1, -1), outer),
        ("TOPPADDING", (0, 1), (-1, -1), gap / 2), ("BOTTOMPADDING", (0, 0), (-1, -2), gap),
    ]))
    return [band, HRFlowable(width="100%", thickness=2.5, color=RED, spaceBefore=0, spaceAfter=0)]


def sign_off(society_name: str, width, note: str, stamp="") -> Table:
    """'For <SOCIETY>', the signature line, Hon. Secretary / Treasurer / Chairman. `stamp` sits beside the signature."""
    sign = Table([
        [_p(note, "small"), _p(f"For {society_name.upper()}", "sign")],
        [stamp, Spacer(1, 8 * mm)],
        ["", _p("HON. SECRETARY / TREASURER / CHAIRMAN", "sign")],
    ], colWidths=[width * 0.45, width * 0.55])
    sign.setStyle(TableStyle([
        ("LINEABOVE", (1, 2), (1, 2), 1.4, INK),
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
        ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("LEFTPADDING", (1, 0), (1, -1), 20), ("RIGHTPADDING", (1, 0), (1, -1), 10),
    ]))
    return sign


COLON_W = 2.5 * mm


def _kv(rows, widths) -> Table:
    """Label / ':' / value triples, as in the bill's details box. `widths` is (label, value); the colon has a column of
    its own so a value that runs to several lines (two owners' names) stays under its first line, not under the label."""
    t = Table([[_p(k, "cell_b"), _p(":"), Paragraph(v, S["cell"])] for k, v in rows],
              colWidths=[widths[0], COLON_W, widths[1] - COLON_W])
    t.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 0.3), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.3),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


# ── The bill ──────────────────────────────────────────────────────────────────

PAGE_MARGINS = dict(leftMargin=12 * mm, rightMargin=12 * mm, topMargin=8 * mm, bottomMargin=10 * mm)


def generate_maintenance_bill_pdf(
    bill: MaintenanceBill,
    settings: Optional[MaintenanceSettings] = None,
    *,
    compress: bool = True,
    element_codes: Optional[Dict[str, str]] = None,
    element_names: Optional[Dict[str, str]] = None,
    accumulated_interest: Decimal = ZERO,
    element_order: Optional[Dict[str, int]] = None,
    last_payment=None,
    advance=None,
    area_based: Optional[set] = None,
) -> bytes:
    """`element_codes`: {charge head name: standard element code} — decides
    which lines are monthly expenses. `accumulated_interest`: the unpaid
    interest inside the bill's arrears (Previous Interest/Late Fees).
    `element_order`: {charge head name: its element's place in the society's list}, the order
    the Boxed bill lists its particulars in. `last_payment`: the flat's most recent payment, printed at the foot
    as its last receipt (not on the ADDA bill)."""
    society = bill.society
    society_name = society.name if society else "Society"
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, title=f"Maintenance Bill {bill.invoice_number}",
        author=society_name, pageCompression=1 if compress else 0, **PAGE_MARGINS,
    )
    doc.build(bill_story(bill, settings, doc.width, element_codes=element_codes, element_names=element_names,
                         accumulated_interest=accumulated_interest,
                         element_order=element_order, last_payment=last_payment, area_based=area_based, advance=advance))
    return buf.getvalue()


def generate_bills_pdf(bills: List[dict], *, title: str, author: str, compress: bool = True) -> bytes:
    """Many bills in one PDF, each on its own page(s), in the order given. Each item is the keyword arguments of
    `bill_story` plus `bill` and `settings`: {"bill", "settings", "element_codes", "accumulated_interest",
    "last_payment"}."""
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=title, author=author, pageCompression=1 if compress else 0,
                            **PAGE_MARGINS)
    story: List = []
    for i, item in enumerate(bills):
        if i:
            story.append(PageBreak())
        story += bill_story(item["bill"], item.get("settings"), doc.width,
                            element_codes=item.get("element_codes"), element_names=item.get("element_names"),
                            accumulated_interest=item.get("accumulated_interest", ZERO),
                            element_order=item.get("element_order"), last_payment=item.get("last_payment"),
                            area_based=item.get("area_based"), advance=item.get("advance"))
    doc.build(story)
    return buf.getvalue()


BRAND_LINE = "Powered by DuxOS Society · society.duxos.in"


def _one_page(story: List, width: float) -> List:
    """A bill is one sheet: when it runs over (the advance adjustment, a receipt, many heads), the whole of it is
    scaled down to fit. KeepInFrame measures as it places, so a bill is laid out once: measuring it here as well made
    printing a whole cycle half as slow again."""
    flat = [x for f in story for x in (f._content if isinstance(f, KeepTogether) else [f])]
    room = A4[1] - PAGE_MARGINS["topMargin"] - PAGE_MARGINS["bottomMargin"] - 12      # less the frame's padding
    return [KeepInFrame(width, room, flat, mode="shrink", hAlign="CENTER", vAlign="TOP")]


def bill_story(bill: MaintenanceBill, settings: Optional[MaintenanceSettings], width: float, **context) -> List:
    """One bill's flowables, fitted to one page, with the product's line at its foot."""
    brand = Paragraph(BRAND_LINE, ParagraphStyle("brand", fontName="Helvetica", fontSize=7, leading=9,
                                                 alignment=TA_CENTER, textColor=colors.HexColor("#6B7280"),
                                                 spaceBefore=3))
    return _one_page([*_layout_story(bill, settings, width, **context), brand], width)


def _layout_story(
    bill: MaintenanceBill,
    settings: Optional[MaintenanceSettings],
    width: float,
    *,
    element_codes: Optional[Dict[str, str]] = None,
    element_names: Optional[Dict[str, str]] = None,
    accumulated_interest: Decimal = ZERO,
    element_order: Optional[Dict[str, int]] = None,
    last_payment=None,
    advance=None,
    area_based: Optional[set] = None,
) -> List:
    """The flowables of one printed bill (the letterhead down to the flat's last receipt), in the layout
    the society chose (`MaintenanceSettings.bill_layout`). `element_order` is used by the Boxed and ADDA layouts."""
    layout = getattr(settings, "bill_layout", None) if settings is not None else None
    if layout == "adda":
        return adda_bill_story(bill, settings, width, advance=advance, element_names=element_names, accumulated_interest=accumulated_interest,
                               element_order=element_order, area_based=area_based)
    if layout in ("boxed", "boxed_plain"):
        return boxed_bill_story(bill, settings, width, advance=advance, element_codes=element_codes, element_names=element_names,
                                accumulated_interest=accumulated_interest,
                                plain_header=(layout == "boxed_plain"), element_order=element_order,
                                last_payment=last_payment)
    if settings is not None and getattr(settings, "bill_layout", None) == "classic":
        return classic_bill_story(bill, settings, width, advance=advance, element_codes=element_codes, element_names=element_names,
                                  accumulated_interest=accumulated_interest, last_payment=last_payment)
    element_codes = element_codes or {}
    society = bill.society
    society_name = society.name if society else "Society"
    flat = bill.flat
    story: List = []
    story += society_header(society, width)
    story.append(Spacer(1, 4 * mm))

    gst_charged = (bill.tax_amount or 0) > 0
    status = bill.bill_status.value
    story.append(_p("Maintenance Bill" + (" / Tax Invoice" if gst_charged else ""), "title"))
    if status == "cancelled":
        story.append(Paragraph("<font color='#B91C1C'><b>CANCELLED</b></font>", S["cell_c"]))
    story.append(Spacer(1, 3 * mm))

    # ── Member and bill details ──
    m = member(flat, bill.resident)
    email = m.email if m and m.email and not m.email.endswith("@duxos.local") else ""
    area = f"{flat.area_sqft:,.0f}" if flat and flat.area_sqft else ""
    cycle = bill.cycle
    p_start = (bill.period_start or cycle.cycle_start) if cycle else None
    p_end = (bill.period_end or cycle.cycle_end) if cycle else None
    period = f"{_dm(p_start)} to {_dm(p_end)}" if cycle else ""
    phone = (m.phone or "").strip() if m else ""
    left = _kv([
        ("Name", "<br/>".join(f"<b>{escape(n)}</b>" for n in member_names(flat, bill.resident))),
        ("Flat No.", escape(flat_label(flat))),
        *([("Area sq ft", area)] if area else []),            # a row with nothing to show is left out
        *([("Mobile No", escape(phone))] if phone else []),
        *([("Mail ID", escape(email))] if email else []),
    ], [24 * mm, width * 0.5 - 12 - 24 * mm - 8])
    van = flat.virtual_account_number if flat else None
    right = _kv([
        ("Bill No.", escape(bill.invoice_number)),
        ("Bill Date", _dm(bill.bill_date)),
        ("Due Date", _dm(bill.due_date)),
        ("Bill Period", period),
        *([("Virtual A/c No.(VAN)", escape(van))] if van else []),
        *[(k, escape(v)) for k, v in (gst_details(society) if gst_charged else [])],
    ], [33 * mm, width * 0.5 - 12 - 33 * mm - 8])
    box = Table([[left, right]], colWidths=[width * 0.5, width * 0.5])
    box.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.8, RULE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12), ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(box)
    story.append(Spacer(1, 4 * mm))

    # ── Heads ──
    lines = [li for li in bill.line_items if not _is_interest(li)]
    amount_of = (lambda li: li.amount) if gst_charged else (lambda li: li.total)
    by_head: Dict[str, Decimal] = {h: ZERO for h in BILL_HEADS}
    for li in lines:
        head = bill_head(li, element_codes.get(li.description))
        by_head[head] = by_head.get(head, ZERO) + Decimal(amount_of(li))     # own categories are not in BILL_HEADS
    heads = sorted(by_head.items(), key=lambda kv: -kv[1])        # largest amount first; equal amounts keep head order
    if gst_charged:
        heads += gst_rows(lines)

    current = sum((Decimal(li.total) for li in lines), ZERO)
    current_interest = (sum((Decimal(li.total) for li in bill.line_items if _is_interest(li)), ZERO)
                        + Decimal(bill.penalty_amount or 0))
    arrears_total = Decimal(bill.previous_dues or 0)
    prev_interest = min(max(Decimal(accumulated_interest or 0), ZERO), max(arrears_total, ZERO))
    arrears = arrears_total - prev_interest
    discount = Decimal(bill.discount_amount or 0)
    round_off = Decimal(bill.round_off or 0)
    payable = current + arrears + current_interest + prev_interest - discount + round_off - (
        advance.amount if advance else ZERO)

    amt_w = 40 * mm
    data = [[_p("No", "cell_b"), _p("Head", "cell_b"), _p("Amount (Rs.)", "cell_rb")]]
    data += [[_p(i), _p(name), _p(_inr(amount), "cell_r")] for i, (name, amount) in enumerate(heads, 1)]
    first_summary = len(data)
    # Summary rows: the label spans No + Head, so it sits in the first cell
    data.append([_p("Current Bill Amount", "cell_rb"), "", _p(_inr(current), "cell_rb")])
    summary = [*arrears_rows("Arrears/Advances", arrears, advance), ("Current Interest/ Late Fees", current_interest),
               ("Previous Interest/ Late Fees", prev_interest)]
    if discount:
        summary.append(("Less: Discount", -discount))
    if round_off:
        summary.append(("Round off", round_off))
    for label, amount in summary:
        data.append([_p(label, "cell_r"), "", _p(_inr(amount), "cell_r")])
    data.append([_p("Total Maintenance Payable Amount", "cell_rb"), "", _p(f"Rs. {_inr(payable)}", "cell_rb")])
    last = len(data) - 1
    t = Table(data, colWidths=[9 * mm, width - 9 * mm - amt_w, amt_w], repeatRows=1)
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.8, RULE),
        ("BACKGROUND", (0, 0), (-1, 0), BAND), ("LINEBELOW", (0, 0), (-1, 0), 0.8, RULE),
        ("LINEAFTER", (0, 0), (0, first_summary - 1), 0.8, RULE),
        ("LINEBEFORE", (2, 0), (2, -1), 0.8, RULE),
        *[("SPAN", (0, r), (1, r)) for r in range(first_summary, len(data))],
        ("BACKGROUND", (0, first_summary), (-1, first_summary), BAND),
        ("LINEABOVE", (0, first_summary), (-1, first_summary), 0.8, RULE),
        ("LINEBELOW", (0, first_summary), (-1, first_summary), 0.8, RULE),
        ("BACKGROUND", (0, last), (-1, last), BAND),
        ("LINEABOVE", (0, last), (-1, last), 0.8, RULE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 1), (-1, -1), 0.8), ("BOTTOMPADDING", (0, 1), (-1, -1), 0.8),
        ("TOPPADDING", (0, 0), (-1, 0), 2.5), ("BOTTOMPADDING", (0, 0), (-1, 0), 2.5),
        ("TOPPADDING", (0, first_summary), (-1, first_summary), 2.5),
        ("BOTTOMPADDING", (0, first_summary), (-1, first_summary), 2.5),
        ("TOPPADDING", (0, last), (-1, last), 2.5), ("BOTTOMPADDING", (0, last), (-1, last), 2.5),
    ]))
    story.append(t)
    story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph(f"<b>Amount payable in words:</b> {escape(rs_in_words(payable))}", S["cell"]))
    story.append(Spacer(1, 3.5 * mm))
    working = _interest_working_table(bill, width)
    if working is not None:
        story += [working, Spacer(1, 5 * mm)]

    # ── Notes ──
    notes: List[str] = []
    if settings and (settings.bank_account_number or settings.upi_id or van):
        pay_to = settings.bank_account_name or society_name
        notes.append("We recommend payment through NEFT, giving following details")
        sub = [f"(a) <b>Beneficiary Name: {escape(pay_to.upper())}</b>"]
        # A flat with a virtual account number pays to it, so the bank can
        # tell which flat paid.
        account = "Virtual Ac No Mentioned Above in Bill" if van else settings.bank_account_number
        if account:
            acct = f"(b) <b>Account No: {escape(account)}</b>"
            if settings.bank_ifsc:
                acct += f" with <b>IFSC Code: {escape(settings.bank_ifsc)}</b>"
            sub.append(acct)
        if settings.bank_name:
            sub.append(f"({chr(97 + len(sub))}) <b>Bank: {escape(settings.bank_name)}</b>")
        if settings.upi_id:
            sub.append(f"({chr(97 + len(sub))}) <b>UPI ID: {escape(settings.upi_id)}</b>")
        notes += ["&nbsp;" + x for x in sub]
    rate = Decimal(settings.interest_rate_pct) if settings and settings.interest_rate_pct is not None else None
    if rate and rate > 0:
        grace = settings.interest_grace_days or 0
        notes.append(f"Interest @ {rate.normalize():f}% p.a. will be charged on dues not paid by the due date"
                     + (f" (grace period {grace} days)." if grace else "."))
    notes.append("Outstanding dues are subject to final audit.")
    if settings and settings.bill_notes:
        notes += [escape(line.strip()) for line in settings.bill_notes.splitlines() if line.strip()]
    # A "Notes" tab over the notes box, as one table so the two line up
    note_rows = [[_p("Notes", "tab"), ""]] + [
        [Paragraph(n if n.startswith("&nbsp;") else f"* {n}", S["note"]), ""] for n in notes]
    nb = Table(note_rows, colWidths=[40 * mm, width - 40 * mm])
    nb.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), BAND), ("BOX", (0, 0), (0, 0), 0.8, RULE),
        ("BOX", (0, 1), (-1, -1), 0.8, RULE),
        *[("SPAN", (0, r), (1, r)) for r in range(1, len(note_rows))],
        ("LEFTPADDING", (0, 1), (-1, -1), 4), ("TOPPADDING", (0, 1), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (0, 0), 3), ("BOTTOMPADDING", (0, 0), (0, 0), 4),
        # tighter when the adjustment table also has to go on the page
        ("TOPPADDING", (0, 1), (-1, 1), 3 if advance else 10),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 4 if advance else 12),
    ]))
    story.append(nb)
    story.append(Spacer(1, (3 if advance else 10) * mm))

    # ── Footer rule, and the flat's last receipt ──
    rule = HRFlowable(width="100%", thickness=2, color=RED)
    foot = Table([[rule, _p("This is a Computer Generated bill, hence no signature is required.", "foot"),
                   HRFlowable(width="100%", thickness=2, color=RED)]],
                 colWidths=[width * 0.22, width * 0.56, width * 0.22])
    foot.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    block = [foot]
    if advance and advance.rows:
        block += [Spacer(1, 3 * mm), advance_table(advance, width)]
    if last_payment is not None:
        block += [Spacer(1, 3 * mm), _receipts_table(last_payment, width)]
    story.append(KeepTogether(block))

    return story


# ── The classic layout ────────────────────────────────────────────────────────
# Every charge head on its own line (heads not charged print 0.00), the totals box, numbered notes, and the receipt slip
# for the flat's last payment at the foot over the signature line: the layout many older societies still print.

def _classic_notes(bill: MaintenanceBill, settings: Optional[MaintenanceSettings], society_name: str, van) -> List[str]:
    notes: List[str] = []
    rate = Decimal(settings.interest_rate_pct) if settings and settings.interest_rate_pct is not None else None
    if rate and rate > 0:
        grace = settings.interest_grace_days or 0
        notes.append(f"Interest @ {rate.normalize():f}% p.a. will be charged on dues not paid by the due date"
                     + (f" (grace period {grace} days)." if grace else "."))
    notes.append("Please mention your flat no. and bill no. on the back of the cheque.")
    if settings and (settings.bank_account_number or settings.upi_id or van):
        pay_to = settings.bank_account_name or society_name
        line = f"You can pay by NEFT to <b>{escape(pay_to.upper())}</b>"
        account = "your Virtual A/c No. shown above" if van else settings.bank_account_number
        if account:
            line += f", A/c No. <b>{escape(account)}</b>"
        if settings.bank_ifsc:
            line += f", IFSC <b>{escape(settings.bank_ifsc)}</b>"
        if settings.bank_name:
            line += f", {escape(settings.bank_name)}"
        if settings.upi_id:
            line += f", or UPI <b>{escape(settings.upi_id)}</b>"
        notes.append(line + ".")
    notes.append("Receipts are subject to realisation of the cheque.")
    notes.append("Outstanding dues are subject to final audit.")
    if settings and settings.bill_notes:
        notes += [escape(line.strip()) for line in settings.bill_notes.splitlines() if line.strip()]
    return notes


def _receipt_slip(payment, flat, resident, width) -> Table:
    """The flat's last receipt, as the slip printed at the foot of the classic bill."""
    cheque = payment.payment_mode == PaymentMode.CHEQUE
    ref = (getattr(payment, "cheque_number", None) or payment.transaction_ref or "") \
        if payment.payment_mode != PaymentMode.CASH else ""
    mode = MODE_LABEL.get(payment.payment_mode, payment.payment_mode.value)
    vide = " ".join(x for x in [mode, ref, payment.bank_name if cheque and payment.bank_name else ""] if x)
    who = member_names(flat, resident)
    amount = payment.amount
    on_bill = getattr(payment, "bill", None)
    towards = (f"Towards Bill No. {escape(on_bill.invoice_number)} Dated : {_dm(on_bill.bill_date)}"
               if on_bill is not None else "Received on account")
    amt_box = Table([[_p(f"Rs. {_inr(amount)}", "cell_rb")]], colWidths=[40 * mm])
    amt_box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, RULE), ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                                 ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    rows = [
        [Paragraph("<font color='#0B4A8B'><b><u>LAST RECEIPT</u></b></font>", S["cell_c"]), "", ""],
        [Paragraph(f"Receipt No.: <b>{escape(payment.receipt_number)}</b>", S["cell"]), "",
         Paragraph(f"Date : <b>{payment.payment_date.strftime('%d/%m/%Y')}</b>", S["cell_r"])],
        [Paragraph("Received with thanks from <b>" + escape(" & ".join(who)) + "</b>", S["cell"]), "",
         Paragraph(f"<b>{escape(flat_label(flat))}</b>", S["cell_r"])],
        [_p(rs_in_words(amount)), "", amt_box],
        [Paragraph(f"Vide {escape(vide)}" if vide else "Vide Cash", S["cell"]), "",
         _p("Subject to realisation of cheque" if cheque else "", "small_r")],
        [Paragraph(towards, S["cell"]), "", ""],
    ]
    t = Table(rows, colWidths=[width * 0.5, width * 0.1, width * 0.4])
    t.setStyle(TableStyle([
        ("ROUNDEDCORNERS", [6, 6, 6, 6]), ("BOX", (0, 0), (-1, -1), 0.8, RULE),
        ("SPAN", (0, 0), (-1, 0)), ("SPAN", (0, 1), (1, 1)), ("SPAN", (0, 2), (1, 2)), ("SPAN", (0, 3), (1, 3)),
        ("SPAN", (0, 4), (1, 4)), ("SPAN", (0, 5), (-1, 5)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, 0), 5), ("BOTTOMPADDING", (0, -1), (-1, -1), 6),
    ]))
    return t


def classic_bill_story(
    bill: MaintenanceBill,
    settings: Optional[MaintenanceSettings],
    width: float,
    *,
    element_codes: Optional[Dict[str, str]] = None,
    element_names: Optional[Dict[str, str]] = None,
    accumulated_interest: Decimal = ZERO,
    last_payment=None,
    advance=None,
) -> List:
    """The flowables of one bill in the classic layout. The same figures as the standard layout, laid out differently:
    each maintenance element is its own line (a charge head prints under the name of the element it was made from, and
    two heads of one element add up to one line), the totals sit in one box with the amount in words, the notes are numbered, and the
    flat's last receipt prints as a slip above the signature line."""
    element_codes = element_codes or {}
    element_names = element_names or {}
    society = bill.society
    society_name = society.name if society else "Society"
    flat = bill.flat
    story: List = []

    # ── Letterhead: a rounded box, the name in blue ──
    address = ", ".join(x for x in [
        (society.address or "").strip() if society else "", society.city if society else None,
        society.state if society else None] if x)
    if society and society.pincode:
        address = f"{address} {society.pincode}".strip()
    name_style = ParagraphStyle("classic_name", parent=S["society"], fontSize=17, leading=21, textColor=ACCENT)
    head_rows = [[Paragraph(escape(society_name.upper()), name_style)]]
    if society and society.registration_number:
        head_rows.append([_p(f"Regn. No. {society.registration_number}", "centre")])
    if address:
        head_rows.append([_p(address.upper(), "centre")])
    ids = [x for x in [f"GSTIN: {society.gst_number}" if society and society.gst_number else "",
                       f"PAN: {society.pan_number}" if society and society.pan_number else ""] if x]
    if ids:
        head_rows.append([_p("   |   ".join(ids), "centre_small")])
    head = Table(head_rows, colWidths=[width])
    head.setStyle(TableStyle([
        ("ROUNDEDCORNERS", [8, 8, 8, 8]), ("BOX", (0, 0), (-1, -1), 0.8, RULE),
        ("TOPPADDING", (0, 0), (-1, 0), 8), ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
        ("TOPPADDING", (0, 1), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -2), 2),
    ]))
    story += [head, Spacer(1, 4 * mm)]

    gst_charged = (bill.tax_amount or 0) > 0
    if bill.bill_status.value == "cancelled":
        story += [Paragraph("<font color='#B91C1C'><b>CANCELLED</b></font>", S["cell_c"]), Spacer(1, 2 * mm)]

    # ── Who the bill is for, and its numbers ──
    m = member(flat, bill.resident)
    area = f"{flat.area_sqft:,.0f}" if flat and flat.area_sqft else ""
    van = flat.virtual_account_number if flat else None
    names = "<br/>".join(f"<b>{escape(n)}</b>" for n in member_names(flat, bill.resident))
    big = ParagraphStyle("classic_big", parent=S["cell_b"], fontSize=11, leading=14)
    left = Table([
        [Paragraph(f"<b>{escape(_bill_month(bill))}</b>", S["cell"]), ""],
        [_p("Name :"), Paragraph(names, ParagraphStyle("classic_names", parent=S["cell"], fontSize=10, leading=13))],
        [_p("FLAT NO"), Paragraph(escape(flat_label(flat)), big)],
    ], colWidths=[18 * mm, width * 0.5 - 18 * mm - 4])
    left.setStyle(TableStyle([
        ("SPAN", (0, 0), (-1, 0)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
    ]))
    rows = [("Bill No.", escape(bill.invoice_number)), ("Bill Date", _d(bill.bill_date)),
            ("Due Date", f"<b>{_d(bill.due_date)}</b>")]
    if area:
        rows.append(("Area Carpet", f"{area} Sq. Feet"))
    if van:
        rows.append(("Virtual A/c No.", escape(van)))
    if gst_charged:
        rows += [(k, escape(v)) for k, v in gst_details(society)]
    right = _kv(rows, [28 * mm, width * 0.5 - 4 - 28 * mm])
    top = Table([[left, right]], colWidths=[width * 0.5, width * 0.5])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, 0), 2),
                             ("LEFTPADDING", (1, 0), (1, 0), 14), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [top, Spacer(1, 4 * mm)]

    # ── Particulars: every head on its own line; heads not charged this time print 0.00 ──
    lines = [li for li in bill.line_items if not _is_interest(li)]
    amount_of = (lambda li: li.amount) if gst_charged else (lambda li: li.total)
    def element_of(description: str) -> str:
        return element_names.get(description, description)

    charged: Dict[str, Decimal] = {}
    for li in lines:
        name = element_of(li.description)
        charged[name] = charged.get(name, ZERO) + Decimal(amount_of(li))
    # the society's other elements, so the bill shows every element it levies (0.00 where nothing is charged this time)
    others = sorted({element_of(head) for head in (element_names or element_codes)} - set(charged))
    heads = sorted(charged.items(), key=lambda kv: -kv[1]) + [(name, ZERO) for name in others]   # largest first
    if gst_charged:
        heads += gst_rows(lines)

    current = sum((Decimal(li.total) for li in lines), ZERO)
    current_interest = (sum((Decimal(li.total) for li in bill.line_items if _is_interest(li)), ZERO)
                        + Decimal(bill.penalty_amount or 0))
    arrears_total = Decimal(bill.previous_dues or 0)
    prev_interest = min(max(Decimal(accumulated_interest or 0), ZERO), max(arrears_total, ZERO))
    arrears = arrears_total - prev_interest
    discount = Decimal(bill.discount_amount or 0)
    round_off = Decimal(bill.round_off or 0)
    payable = current + arrears + current_interest + prev_interest - discount + round_off - (
        advance.amount if advance else ZERO)

    amt_w = 42 * mm
    spaced = ParagraphStyle("classic_spaced", parent=S["cell"], fontSize=9, leading=11, spaceBefore=0)
    data = [[Paragraph("P a r t i c u l a r s", spaced), Paragraph("Amount (in Rs.)", S["cell_r"])]]
    data += [[_p(name), _p(_inr(amount), "cell_r")] for name, amount in heads]
    heads_end = len(data) - 1
    t1 = Table(data, colWidths=[width - amt_w, amt_w])
    t1.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 1, INK), ("LINEBELOW", (0, 0), (-1, 0), 1, INK), ("LINEBEFORE", (1, 0), (1, -1), 1, INK),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 14),
        ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("TOPPADDING", (0, 0), (-1, 0), 3), ("BOTTOMPADDING", (0, 0), (-1, 0), 3),
        ("BOTTOMPADDING", (0, heads_end), (-1, heads_end), 8),
    ]))

    summary = [("Total :", current, False),
               *[(f"{label} :", amount, False) for label, amount in arrears_rows("Arrears / Advance", arrears, advance)],
               ("Accumulated Interest :", prev_interest, False),
               ("Current Interest / Late Fees :", current_interest, False)]
    if discount:
        summary.append(("Less: Discount :", -discount, False))
    if round_off:
        summary.append(("Round off :", round_off, False))
    summary.append(("Grand Total :", payable, True))
    srows = [[_p(rs_in_words(payable)), _p(label, "cell_rb" if bold else "cell_r"),
              _p(_inr(amount), "cell_rb" if bold else "cell_r")] for label, amount, bold in summary]
    for r in srows[1:]:
        r[0] = ""
    t2 = Table(srows, colWidths=[(width - amt_w) * 0.42, (width - amt_w) * 0.58, amt_w])
    t2.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 1, INK), ("LINEBEFORE", (2, 0), (2, -1), 1, INK),
        ("SPAN", (0, 0), (0, -1)), ("VALIGN", (0, 0), (0, 0), "TOP"), ("VALIGN", (1, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 14),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("LINEABOVE", (0, -1), (-1, -1), 0.6, RULE),
    ]))
    story += [t1, t2, Spacer(1, 3 * mm)]
    working = _interest_working_table(bill, width)
    if working is not None:
        story += [working, Spacer(1, 3 * mm)]

    # ── Numbered notes ──
    notes_style = ParagraphStyle("classic_notes", parent=S["note"], fontSize=8, leading=10.5)
    story.append(_p("Notes :", "small"))
    story += [Paragraph(f"{i}. {n}", notes_style) for i, n in enumerate(_classic_notes(bill, settings, society_name, van), 1)]
    story.append(Spacer(1, 4 * mm))

    # ── The last receipt's slip, and the signature line ──
    block: List = []
    if advance and advance.rows:
        block += [advance_table(advance, width), Spacer(1, 3 * mm)]
    if last_payment is not None:
        block += [_receipt_slip(last_payment, flat, bill.resident, width), Spacer(1, 3 * mm)]
    block.append(sign_off(society_name, width, ""))
    story.append(KeepTogether(block))
    return story


# ── The boxed layout ──────────────────────────────────────────────────────────
# One framed page: the society's name over a line of address and e-mail, the member and bill details side by side, the
# particulars (only the heads charged this time, each on its own numbered line) with the totals, the amount in words,
# the bank details beside the billing-period note, numbered terms, and the receipt(s) for what was paid against the
# previous bill. The layout many societies that bill quarterly print.

def inr_words(v) -> str:
    """The boxed bill's style: 11790 -> 'INR Eleven Thousand Seven Hundred Ninety Only.'"""
    rupees, paise = _split(v)
    words = f"INR {_indian_words(rupees)}"
    if paise:
        words += f" and Paise {_indian_words(paise)}"
    return words + " Only."


def _short_date(value: Optional[date]) -> str:
    """1-Jul-26"""
    return f"{value.day}-{value:%b-%y}" if value else "-"


def _period_note(start: date, end: date) -> str:
    if (start.year, start.month) == (end.year, end.month):
        return f"Maintenance Charges For {start:%B %Y}"
    return f"Maintenance Charges From {start:%B %Y} to {end:%B %Y}"


def _paid_by(payment) -> str:
    """'By Cheque No. 531615 Dated 10-Apr-26 Drawn on <bank>' / 'By Cash' / 'By UPI Ref ... Dated ...'."""
    dated = f"Dated {_short_date(payment.payment_date)}"
    if payment.payment_mode == PaymentMode.CASH:
        return "By Cash"
    ref = getattr(payment, "cheque_number", None) or payment.transaction_ref or ""
    if payment.payment_mode == PaymentMode.CHEQUE:
        out = f"By Cheque No. {ref} {dated}".replace("  ", " ")
        return out + (f" Drawn on {payment.bank_name}" if payment.bank_name else "")
    mode = MODE_LABEL.get(payment.payment_mode, payment.payment_mode.value)
    return " ".join(x for x in [f"By {mode}", f"Ref {ref}" if ref else "", dated] if x)


def boxed_bill_story(
    bill: MaintenanceBill,
    settings: Optional[MaintenanceSettings],
    width: float,
    *,
    element_codes: Optional[Dict[str, str]] = None,
    element_names: Optional[Dict[str, str]] = None,
    accumulated_interest: Decimal = ZERO,
    plain_header: bool = False,
    element_order: Optional[Dict[str, int]] = None,
    last_payment=None,
    advance=None,
) -> List:
    """The flowables of one bill in the boxed layout: the same figures as the other layouts, laid out as one framed page.
    `plain_header`: the society's name in plain black type over its address, e-mail and registration number, inside the
    frame (the original Boxed letterhead); otherwise the grey letterhead band and the "Maintenance Bill" title.
    `element_order`: {charge head name: its element's place in the society's list}, the order the particulars print
    in. `last_payment`: the flat's most recent payment, printed as its last receipt."""
    element_names = element_names or {}
    society = bill.society
    society_name = society.name if society else "Society"
    flat = bill.flat
    van = flat.virtual_account_number if flat else None
    gst_charged = (bill.tax_amount or 0) > 0
    LINE = colors.black

    st = {
        "name": ParagraphStyle("bx_name", parent=_base, fontName="Helvetica-Bold", fontSize=15, leading=19,
                               alignment=TA_CENTER),
        "addr": ParagraphStyle("bx_addr", parent=_base, fontSize=7, leading=9, alignment=TA_CENTER),
        "reg": ParagraphStyle("bx_reg", parent=_base, fontSize=8.5, leading=11, alignment=TA_CENTER),
        "t": ParagraphStyle("bx_t", parent=_base, fontSize=9, leading=11.5),
        "tb": ParagraphStyle("bx_tb", parent=_base, fontName="Helvetica-Bold", fontSize=9, leading=11.5),
        "tr": ParagraphStyle("bx_tr", parent=_base, fontSize=9, leading=11.5, alignment=TA_RIGHT),
        "trb": ParagraphStyle("bx_trb", parent=_base, fontName="Helvetica-Bold", fontSize=9, leading=11.5,
                              alignment=TA_RIGHT),
        "tc": ParagraphStyle("bx_tc", parent=_base, fontSize=9, leading=11.5, alignment=TA_CENTER),
        "hd": ParagraphStyle("bx_hd", parent=_base, fontName="Helvetica-Bold", fontSize=9, leading=11.5,
                             alignment=TA_CENTER),
        "small": ParagraphStyle("bx_small", parent=_base, fontSize=7.5, leading=9.5),
        "smallb": ParagraphStyle("bx_smallb", parent=_base, fontName="Helvetica-Bold", fontSize=7.5, leading=9.5),
        "terms": ParagraphStyle("bx_terms", parent=_base, fontSize=8, leading=10.5),
    }

    def P(text, style="t"):
        return Paragraph(text, st[style])

    def frame(rows, widths, extra=()):
        t = Table(rows, colWidths=widths)
        t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.9, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                               ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5), *extra]))
        return t

    story: List = []

    if plain_header:
        # ── Letterhead, as the original Boxed page: name, address and e-mail, registration no., in the frame ──
        address = ", ".join(x for x in [
            (society.address or "").strip() if society else "", society.city if society else None,
            society.state if society else None] if x)
        if society and society.pincode:
            address = f"{address} {society.pincode}".strip()
        line2 = " , ".join(x for x in [
            address.upper(), f"E-Mail : {society.contact_email}" if society and society.contact_email else ""] if x)
        rows = [[P(escape(society_name.upper()), "name")]]
        if line2:
            rows.append([P(escape(line2), "addr")])
        ids = [x for x in [
            f"Registration No. : {society.registration_number}" if society and society.registration_number else "",
            f"PAN : {society.pan_number}" if society and society.pan_number else "",
            f"GSTIN : {society.gst_number}" if society and society.gst_number else ""] if x]
        if ids:
            rows.append([P(escape("   |   ".join(ids)), "reg")])
        story.append(frame(rows, [width], [("TOPPADDING", (0, 0), (-1, 0), 4)]))
        if bill.bill_status.value == "cancelled":
            story += [Paragraph("<font color='#B91C1C'><b>CANCELLED</b></font>", S["cell_c"])]
    else:
        # ── Letterhead: the grey band with the society's name, Regn. No. | PAN and address over a red rule, then the
        # title ──
        story += society_header(society, width)
        story.append(Spacer(1, 3 * mm))
        story.append(_p("Maintenance Bill" + (" / Tax Invoice" if gst_charged else ""), "title"))
        story.append(Spacer(1, 2 * mm))
        if bill.bill_status.value == "cancelled":
            story += [Paragraph("<font color='#B91C1C'><b>CANCELLED</b></font>", S["cell_c"]), Spacer(1, 1 * mm)]

    # ── To / bill details ──
    cycle = bill.cycle
    p_start = (bill.period_start or cycle.cycle_start) if cycle else bill.bill_date
    p_end = (bill.period_end or cycle.cycle_end) if cycle else bill.bill_date
    area = f"{flat.area_sqft:,.0f}" if flat and flat.area_sqft else ""
    names = " & ".join(member_names(flat, bill.resident))
    label = flat_label(flat)
    left = Table([[P("To,", "tb")], [P(f"{escape(label)} {escape(names)}", "tb")], [""],
                  [P(f"Flat No.  &nbsp;&nbsp;: &nbsp;<b>{escape(label)}</b>")]],
                 colWidths=[width * 0.5 - 8])
    left.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                              ("TOPPADDING", (0, 0), (-1, -1), 0.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5)]))
    right_rows = [("Bill No.", escape(bill.invoice_number)), ("Date", _short_date(bill.bill_date)),
                  ("Due Date", _short_date(bill.due_date))]
    if area:
        right_rows.insert(1, ("Area (SqFt.)", area))
    if van:
        right_rows.append(("Virtual A/c No.", escape(van)))
    if gst_charged:
        right_rows += [(k, escape(v)) for k, v in gst_details(society)]
    right_rows.append(("Billing Period", f"{_short_date(p_start)} to {_short_date(p_end)}"))
    right = Table([[P(k, "tb"), P(":"), P(v)] for k, v in right_rows],
                  colWidths=[26 * mm, 3 * mm, width * 0.5 - 26 * mm - 3 * mm - 8])
    right.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                               ("TOPPADDING", (0, 0), (-1, -1), 0.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5)]))
    story.append(frame([[left, right]], [width * 0.5, width * 0.5]))

    # ── Particulars ──
    lines = [li for li in bill.line_items if not _is_interest(li)]
    amount_of = (lambda li: li.amount) if gst_charged else (lambda li: li.total)
    charged: Dict[str, Decimal] = {}
    for li in lines:
        name = element_names.get(li.description, li.description)
        charged[name] = charged.get(name, ZERO) + Decimal(amount_of(li))
    # In the order the society arranged its elements in (Maintenance Elements screen), or, if it chose, the largest
    # amount first. A head with no element, or no order given, goes after the others in the order the bill lines
    # were made.
    order = element_order or {}
    place: Dict[str, int] = {}
    for li in lines:
        name = element_names.get(li.description, li.description)
        place[name] = min(place.get(name, 10 ** 9), order.get(li.description, 10 ** 9))
    if getattr(settings, "particulars_order", None) == "amount":
        # the society chose the largest amount first; equal amounts keep the element order
        ranked = sorted(enumerate(charged.items()), key=lambda pair: (-pair[1][1], place[pair[1][0]], pair[0]))
    else:
        ranked = sorted(enumerate(charged.items()), key=lambda pair: (place[pair[1][0]], pair[0]))
    heads = [(n, a) for _, (n, a) in ranked if a]                # only what is charged this time
    if gst_charged:
        heads += gst_rows(lines)

    current = sum((Decimal(li.total) for li in lines), ZERO)
    current_interest = (sum((Decimal(li.total) for li in bill.line_items if _is_interest(li)), ZERO)
                        + Decimal(bill.penalty_amount or 0))
    arrears_total = Decimal(bill.previous_dues or 0)
    prev_interest = min(max(Decimal(accumulated_interest or 0), ZERO), max(arrears_total, ZERO))
    arrears = arrears_total - prev_interest
    discount = Decimal(bill.discount_amount or 0)
    round_off = Decimal(bill.round_off or 0)
    payable = current + arrears + current_interest + prev_interest - discount + round_off - (
        advance.amount if advance else ZERO)

    no_w, amt_w = 12 * mm, 40 * mm
    data = [[P("Sr.<br/>No.", "hd"), Paragraph("P A R T I C U L A R S", st["hd"]), P("Amount (INR)", "hd")]]
    data += [[P(str(i), "tc"), P(escape(name)), P(_inr(amount), "tr")] for i, (name, amount) in enumerate(heads, 1)]
    body_end = len(data) - 1
    filler = max(3 * mm, 92 * mm - 4.9 * mm * len(heads))        # keeps the totals toward the foot of the page
    data.append(["", "", ""])
    summary = [("Total", current, True)]
    for label_, amount_ in [*arrears_rows("Arrears / Advance", arrears, advance), ("Accumulated Interest", prev_interest),
                            ("Current Interest / Late Fees", current_interest)]:
        if amount_:
            summary.append((label_, amount_, False))
    if discount:
        summary.append(("Less: Discount", -discount, False))
    if round_off:
        summary.append(("Round off", round_off, False))
    first_summary = len(data)
    for label_, amount_, bold in summary:
        data.append([P(label_, "trb" if bold else "tr"), "", P(_inr(amount_), "trb" if bold else "tr")])
    data.append([P("Grand Total", "trb"), "", P(f"Rs. {_inr(payable)}", "trb")])
    def particulars_table(gap: float) -> Table:
        """The particulars with a blank gap of `gap` between the heads and the totals."""
        heights = [None] * len(data)
        heights[body_end + 1] = gap
        t = Table(data, colWidths=[no_w, width - no_w - amt_w, amt_w], rowHeights=heights)
        t.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.9, LINE), ("LINEBELOW", (0, 0), (-1, 0), 0.9, LINE),
            ("LINEAFTER", (0, 0), (0, first_summary - 1), 0.9, LINE),
            ("LINEBEFORE", (2, 0), (2, -1), 0.9, LINE),
            *[("SPAN", (0, r), (1, r)) for r in range(first_summary, len(data))],
            ("LINEABOVE", (0, len(data) - 1), (-1, len(data) - 1), 0.9, LINE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ("TOPPADDING", (0, 0), (-1, 0), 2), ("BOTTOMPADDING", (0, 0), (-1, 0), 2),
            ("TOPPADDING", (0, len(data) - 1), (-1, len(data) - 1), 3),
            ("BOTTOMPADDING", (0, len(data) - 1), (-1, len(data) - 1), 3),
        ]))
        return t

    table_at = len(story)
    story += [particulars_table(filler), frame([[P(f"<b>Amount In Words : {escape(inr_words(payable))}</b>")]], [width])]

    working = _interest_working_table(bill, width)
    if working is not None:
        story += [Spacer(1, 2 * mm), working, Spacer(1, 2 * mm)]

    # ── Billing-period note, and the bank details ──
    note = Paragraph(f"<b>Note : {_period_note(p_start, p_end)}</b>", st["smallb"])
    bank_rows = []
    if settings:
        if van:
            bank_rows.append(("Virtual A/c No.", van))
        elif settings.bank_account_number:
            bank_rows.append(("A/c No.", settings.bank_account_number))
        if settings.bank_name:
            bank_rows.insert(0, ("Bank Name", settings.bank_name))
        if settings.bank_ifsc:
            bank_rows.append(("IFS Code", settings.bank_ifsc))
        if settings.upi_id:
            bank_rows.append(("UPI ID", settings.upi_id))
    if bank_rows:
        bank = Table([[P("Company's Bank Details", "t"), "", ""]] + [
            [P(k, "small"), P(":", "small"), P(f"<b>{escape(v)}</b>", "small")] for k, v in bank_rows],
            colWidths=[26 * mm, 3 * mm, width * 0.55 - 29 * mm])
        bank.setStyle(TableStyle([("SPAN", (0, 0), (-1, 0)), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                  ("TOPPADDING", (0, 0), (-1, -1), 0.3), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.3)]))
        story.append(frame([[note, bank]], [width * 0.45, width * 0.55]))
    else:
        story.append(frame([[note]], [width]))

    # ── Terms & Conditions ──
    pay_to = ((settings.bank_account_name if settings else None) or society_name).upper()
    terms = [f"PLEASE PAY BY A/C PAYEE CHEQUE ONLY IN FAVOUR OF - {escape(pay_to)}"]
    rate = Decimal(settings.interest_rate_pct) if settings and settings.interest_rate_pct is not None else None
    if rate and rate > 0:
        grace = settings.interest_grace_days or 0
        terms.append(f"INTEREST WILL BE CHARGED @ {rate.normalize():f}% P.A. ON OUTSTANDING MAINTENANCE"
                     + (f" (GRACE PERIOD {grace} DAYS)" if grace else ""))
    if settings and settings.bill_notes:
        terms += [escape(x.strip()).upper() for x in settings.bill_notes.splitlines() if x.strip()]
    story.append(frame([[P("<b>Terms &amp; Conditions :</b>", "t")]] + [
        [Paragraph(f"<b>{i}.</b>&nbsp;&nbsp;{x}", st["terms"])] for i, x in enumerate(terms, 1)], [width],
        [("TOPPADDING", (0, 1), (-1, -1), 0.5), ("BOTTOMPADDING", (0, 1), (-1, -1), 0.5)]))

    # ── The flat's last receipt ──
    def receipt_frame(payment, amount, against: str, title: str):
        cheque = payment.payment_mode == PaymentMode.CHEQUE
        rows = [
            [Paragraph(f"<b>{title}</b>", st["hd"])],
            [Table([[P(f"<b>Receipt No. :</b> {escape(payment.receipt_number)}", "t"),
                     P(f"<b>Receipt Date :</b> {payment.payment_date.day}-{payment.payment_date.month}-"
                       f"{payment.payment_date.year}", "tr")]], colWidths=[width * 0.5 - 8, width * 0.5 - 8],
                   style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                          ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)])],
            [P(f"Received with thanks From <b>{escape(label)} {escape(names)}</b> Unit No. :<b>{escape(label)}</b> "
               f"Sum of Rs. <b>{_inr(amount)}</b> ( {escape(inr_words(amount).replace('INR ', '').rstrip('.'))} ) "
               f"{escape(_paid_by(payment))} {against}")],
            [P(f"Total Receipt &nbsp;&nbsp;&nbsp;&nbsp;: <b>{_inr(amount)}</b>")],
            [P("Subject to realization of Cheque" if cheque else "")],
        ]
        return frame(rows, [width])

    if advance and advance.rows:
        story += [Spacer(1, 1.5 * mm), advance_table(advance, width)]
    if last_payment is not None:
        against = f"Against Ref No Bill /{escape(last_payment.bill.invoice_number)}" \
            if getattr(last_payment, "bill", None) is not None else "On account"
        story.append(receipt_frame(last_payment, last_payment.amount, against, "L A S T &nbsp; R E C E I P T"))

    story.append(Spacer(1, 1.5 * mm))
    story.append(Paragraph("<b>This is a Computer Generated Invoice. No Need for Signature</b>", S["foot"]))

    # Keep the bill on one page: the blank gap above the totals gives way to whatever else the bill carries (arrears,
    # interest working, a receipt). It only ever shrinks; a bill too long even without the gap runs on to a second page.
    page_room = (A4[1] - PAGE_MARGINS["topMargin"] - PAGE_MARGINS["bottomMargin"]) - 12 - 3 * mm   # frame padding, margin
    others = sum(f.wrap(width, 10 ** 6)[1] for i, f in enumerate(story) if i != table_at)
    table_height = story[table_at].wrap(width, 10 ** 6)[1]
    fitted = min(filler, max(3 * mm, page_room - others - (table_height - filler)))
    if abs(fitted - filler) > 0.5:
        story[table_at] = particulars_table(fitted)
    return story


# ── The ADDA layout ───────────────────────────────────────────────────────────
# The invoice many apartment-management apps print: "INVOICE" over a centred letterhead, the unit and who it is for on
# the left with the invoice number, dates and period on the right, an Accounts / Rate-Comments / Amount table with one
# shaded row per maintenance element, Current Total and Payable with the amount in words, and the society's own payment
# details below.

_ADDA_HEAD = colors.HexColor("#E3EEFB")
_ADDA_ROWS = (colors.HexColor("#EEF3FA"), colors.HexColor("#F7F7F7"))


def _adda_period(start: date, end: date) -> str:
    """'Jul-Aug-Sep 2026'; over a year end 'Nov-Dec 2026-Jan 2027'."""
    months, cur = [], date(start.year, start.month, 1)
    while cur <= end:
        months.append(cur)
        cur = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
    if months[0].year == months[-1].year:
        return "-".join(f"{m:%b}" for m in months) + f" {months[0].year}"
    return " ".join(f"{m:%b}" if m.year == months[0].year else "" for m in months).strip().replace(" ", "-") \
        + f" {months[0].year}-" + "-".join(f"{m:%b}" for m in months if m.year != months[0].year) + f" {months[-1].year}"


def _adda_comment(amount: Decimal, months: Decimal, area, area_based: bool) -> str:
    """How the amount came about: '702 Sq.ft x Rs.0.19010 per Sq.ft/month x 3 months' or 'Rs.10.00/month x 3 months'."""
    m = months if months > 0 else Decimal(1)
    count = f"{int(m)}" if m == int(m) else f"{m:.2f}"
    unit = "month" if m == 1 else "months"
    if area_based and area:
        return f"{Decimal(area):,.0f} Sq.ft x Rs.{amount / Decimal(area) / m:.5f} per Sq.ft/month x {count} {unit}"
    return f"Rs.{amount / m:.2f}/month x {count} {unit}"


def adda_bill_story(
    bill: MaintenanceBill,
    settings: Optional[MaintenanceSettings],
    width: float,
    *,
    element_names: Optional[Dict[str, str]] = None,
    accumulated_interest: Decimal = ZERO,
    element_order: Optional[Dict[str, int]] = None,
    area_based: Optional[set] = None,
    advance=None,
) -> List:
    """The flowables of one bill in the ADDA layout. `area_based`: the names of the charge heads worked out on the
    flat's area (per sq ft, a % of its construction cost, a budget split by area); their Rate/Comments say so."""
    element_names = element_names or {}
    area_based = area_based or set()
    society = bill.society
    society_name = society.name if society else "Society"
    flat = bill.flat
    van = flat.virtual_account_number if flat else None
    gst_charged = (bill.tax_amount or 0) > 0
    st = {
        "title": ParagraphStyle("ad_title", parent=_base, fontName="Helvetica", fontSize=11, leading=14,
                                alignment=TA_CENTER),
        "name": ParagraphStyle("ad_name", parent=_base, fontName="Helvetica-Bold", fontSize=11, leading=14,
                               alignment=TA_CENTER),
        "addr": ParagraphStyle("ad_addr", parent=_base, fontSize=7.5, leading=10, alignment=TA_CENTER),
        "unit": ParagraphStyle("ad_unit", parent=_base, fontSize=11, leading=14),
        "small": ParagraphStyle("ad_small", parent=_base, fontSize=7.5, leading=9.5),
        "small_r": ParagraphStyle("ad_small_r", parent=_base, fontSize=7.5, leading=9.5, alignment=TA_RIGHT),
        "mini": ParagraphStyle("ad_mini", parent=_base, fontSize=6.5, leading=8.5),
        "tot": ParagraphStyle("ad_tot", parent=_base, fontSize=10, leading=13, alignment=TA_RIGHT),
        "foot": ParagraphStyle("ad_foot", parent=_base, fontSize=6.5, leading=8, alignment=TA_CENTER),
    }

    def P(text, style="small") -> Paragraph:
        return Paragraph(text, st[style] if isinstance(style, str) else style)

    story: List = [P("INVOICE", "title"), Spacer(1, 4 * mm), P(escape(society_name), "name")]
    address = ", ".join(x for x in [(society.address or "").strip() if society else "", society.city if society else None,
                                    society.state if society else None] if x)
    if society and society.pincode:
        address = f"{address} - {society.pincode}".strip()
    if address:
        story.append(P(escape(address), "addr"))
    ids = [x for x in [f"Society Reg No : {escape(society.registration_number)}" if society and society.registration_number else "",
                       f"PAN : {escape(society.pan_number)}" if society and society.pan_number else ""] if x]
    if ids:
        story.append(P(" | ".join(ids), "addr"))
    if society and society.gst_number:
        story.append(P(f"GSTIN : {escape(society.gst_number)}", "addr"))
    story.append(Spacer(1, 6 * mm))

    # ── Unit and who it is for, and the invoice's own numbers ──
    cycle = bill.cycle
    p_start = bill.period_start or (cycle.cycle_start if cycle else bill.bill_date)
    p_end = bill.period_end or (cycle.cycle_end if cycle else bill.bill_date)
    names = " &amp; ".join(escape(n) for n in member_names(flat, bill.resident))
    left = Table([[P(f"Unit : {escape(flat_label(flat))}", "unit")],
                  [P(f"Kind Attn. : {names}", "small")]], colWidths=[width * 0.58])
    right_rows = [("Invoice No", escape(bill.invoice_number)), ("Invoice Date", f"{bill.bill_date:%d-%b-%Y}"),
                  ("Due Date", f"{bill.due_date:%d-%b-%Y}"),
                  ("Invoice Period", _adda_period(p_start, p_end))]
    if van:
        right_rows.append(("Virtual A/c No.", escape(van)))
    right = Table([[P(f"{k} : {v}", "small_r")] for k, v in right_rows], colWidths=[width * 0.42])
    for t in (left, right):
        t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                               ("TOPPADDING", (0, 0), (-1, -1), 0.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5)]))
    top = Table([[left, right]], colWidths=[width * 0.58, width * 0.42])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 4),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [top, Spacer(1, 3 * mm)]

    # ── Accounts: one row per element, in the society's order or largest first ──
    lines = [li for li in bill.line_items if not _is_interest(li)]
    amount_of = (lambda li: li.amount) if gst_charged else (lambda li: li.total)
    charged: Dict[str, Decimal] = {}
    on_area: Dict[str, bool] = {}
    place: Dict[str, int] = {}
    order = element_order or {}
    for li in lines:
        name = element_names.get(li.description, li.description)
        charged[name] = charged.get(name, ZERO) + Decimal(amount_of(li))
        on_area[name] = on_area.get(name, True) and li.description in area_based
        place[name] = min(place.get(name, 10 ** 9), order.get(li.description, 10 ** 9))
    if getattr(settings, "particulars_order", None) == "elements":
        ranked = sorted(enumerate(charged.items()), key=lambda pair: (place[pair[1][0]], pair[0]))
    else:
        ranked = sorted(enumerate(charged.items()), key=lambda pair: (-pair[1][1], place[pair[1][0]], pair[0]))
    months = calendar_months(p_start, p_end)
    area = flat.area_sqft if flat and flat.area_sqft else None
    rows = [(name, _adda_comment(amount, months, area, on_area[name]), amount) for _, (name, amount) in ranked if amount]
    if gst_charged:
        rows += [(label, "", amount) for label, amount in gst_rows(lines)]

    current = sum((Decimal(li.total) for li in lines), ZERO)
    current_interest = (sum((Decimal(li.total) for li in bill.line_items if _is_interest(li)), ZERO)
                        + Decimal(bill.penalty_amount or 0))
    arrears_total = Decimal(bill.previous_dues or 0)
    prev_interest = min(max(Decimal(accumulated_interest or 0), ZERO), max(arrears_total, ZERO))
    arrears = arrears_total - prev_interest
    discount = Decimal(bill.discount_amount or 0)
    round_off = Decimal(bill.round_off or 0)
    payable = current + arrears + current_interest + prev_interest - discount + round_off - (
        advance.amount if advance else ZERO)

    cw = [width * 0.30, width * 0.52, width * 0.18]
    data = [[P("Accounts", "small"), P("Rate/Comments", "small"), P("Amount", "small_r")]]
    data += [[P(escape(name)), P(escape(comment), "mini"), P(_inr(amount), "small_r")] for name, comment, amount in rows]
    t = Table(data, colWidths=cw)
    style = [("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#C9D6EA")), ("BACKGROUND", (0, 0), (-1, 0), _ADDA_HEAD),
             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 8),
             ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 3),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]
    style += [("BACKGROUND", (0, i), (-1, i), _ADDA_ROWS[(i - 1) % 2]) for i in range(1, len(data))]
    t.setStyle(TableStyle(style))
    story += [t, Spacer(1, 4 * mm)]

    # ── Totals: Current Total, what else is due, Payable and the amount in words ──
    tot = [("Current Total", current)]
    for label, amount in [*arrears_rows("Arrears / Advance", arrears, advance), ("Previous Interest / Late Fees", prev_interest),
                          ("Current Interest / Late Fees", current_interest)]:
        if amount:
            tot.append((label, amount))
    if discount:
        tot.append(("Less: Discount", -discount))
    if round_off:
        tot.append(("Round off", round_off))
    tot.append(("Payable", payable))
    trows = [[P(label, "tot"), P(f"Rs.{_inr(amount)}" if label == "Payable" or i == 0 else _inr(amount), "tot")]
             for i, (label, amount) in enumerate(tot)]
    tt = Table(trows, colWidths=[width * 0.80, width * 0.20])
    tt.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                            ("LINEABOVE", (1, 0), (1, 0), 0.5, colors.HexColor("#CCCCCC")),
                            ("LINEABOVE", (1, len(trows) - 1), (1, len(trows) - 1), 0.5, colors.HexColor("#CCCCCC"))]))
    story += [tt, P(escape(amount_in_words(payable)), "small_r"), Spacer(1, 8 * mm)]
    if advance and advance.rows:
        story += [advance_table(advance, width), Spacer(1, 4 * mm)]

    working = _interest_working_table(bill, width)
    if working is not None:
        story += [working, Spacer(1, 4 * mm)]

    # ── How to pay: the society's own details ──
    pay_to = (settings.bank_account_name if settings else None) or society_name
    story.append(P("<b>For payment through NEFT/RTGS or UPI</b>", st["small"]))
    pay = [("Account Name", pay_to)]
    if settings:
        if van:
            pay.append(("Virtual A/c No.", van))
        elif settings.bank_account_number:
            pay.append(("Account Number", settings.bank_account_number))
        if settings.bank_ifsc:
            pay.append(("IFSC Code", settings.bank_ifsc))
        if settings.bank_name:
            pay.append(("Bank Name", settings.bank_name))
        if settings.upi_id:
            pay.append(("UPI ID", settings.upi_id))
    story += [P(f"{k}: {escape(v)}", "small") for k, v in pay]
    story.append(Spacer(1, 3 * mm))
    notes = []
    rate = Decimal(settings.interest_rate_pct) if settings and settings.interest_rate_pct is not None else None
    if rate and rate > 0:
        grace = settings.interest_grace_days or 0
        notes.append(f"Interest is charged @ {rate.normalize():f}% p.a. on outstanding maintenance"
                     + (f" (grace period {grace} days)." if grace else "."))
    if settings and settings.bill_notes:
        notes += [escape(x.strip()) for x in settings.bill_notes.splitlines() if x.strip()]
    story += [P(x, "small") for x in notes]
    story += [Spacer(1, 6 * mm), P("Electronically Generated, does not require Signature.", "foot")]
    return story


def _interest_working_table(bill: MaintenanceBill, width) -> Optional[Table]:
    """'Interest working': for each earlier bill the interest was charged on, the unpaid amount, the days it ran and the
    rate, so a member can check the Interest line. Nothing for a bill with no interest or made before this was kept."""
    try:
        rows_in = json.loads(bill.interest_working) if bill.interest_working else []
    except ValueError:
        rows_in = []
    if not rows_in:
        return None

    def day(iso):
        return date.fromisoformat(iso).strftime("%d-%b-%y")

    head = ["Bill No.", "Unpaid (Rs.)", "From", "To", "Days", "Rate % p.a.", "Interest (Rs.)"]
    rows = [[_p("Interest working", "cell_cb")] + [""] * 6, [_p(h, "rc_b") for h in head]]
    total = ZERO
    for r in rows_in:
        total += Decimal(r["interest"])
        rows.append([_p(r["bill"], "rc"), _p(_inr(Decimal(r["principal"])), "rc_r"), _p(day(r["from"]), "rc"),
                     _p(day(r["to"]), "rc"), _p(str(r["days"]), "rc_r"), _p(r["rate"], "rc_r"),
                     _p(_inr(Decimal(r["interest"])), "rc_r")])
    rows.append([_p("Total interest", "rc_b")] + [""] * 5 + [_p(_inr(total), "rc_r")])
    widths = [30 * mm, 26 * mm, 22 * mm, 22 * mm, 14 * mm, 22 * mm]
    widths.append(width - sum(widths))
    last = len(rows) - 1
    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.8, RULE), ("INNERGRID", (0, 1), (-1, -1), 0.6, RULE),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, RULE), ("SPAN", (0, 0), (-1, 0)), ("SPAN", (0, last), (5, last)),
        ("BACKGROUND", (0, last), (-1, last), BAND),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t


def _against(payment) -> str:
    """The bill a payment was recorded against, or "On account"."""
    on_bill = getattr(payment, "bill", None)
    return f"Bill No. {on_bill.invoice_number}" if on_bill is not None else "On account"


def _receipts_table(p, width) -> Table:
    """'Last Receipt' — the flat's most recent payment, in full."""
    head = ["Receipt No.", "Date", "Amount", "Tra. Type", "Reference No.", "Cheque Bank Name", "Narration:"]
    cheque = p.payment_mode == PaymentMode.CHEQUE
    ref = (getattr(p, "cheque_number", None) or p.transaction_ref or "") if p.payment_mode != PaymentMode.CASH else ""
    narration = (p.notes or "").strip() or "Maintenance payment"
    rows = [[_p(f"Last Receipt: {_against(p)}", "cell_cb")] + [""] * 6,
            [_p(h, "rc_b") for h in head],
            [_p(p.receipt_number, "rc"), _p(p.payment_date.strftime("%d-%b-%y"), "rc"),
             _p(_inr(p.amount), "rc_r"), _p(MODE_LABEL.get(p.payment_mode, p.payment_mode.value).upper(), "rc"),
             _p(ref, "rc"), _p(p.bank_name if cheque and p.bank_name else "", "rc"), _p(narration, "rc")]]
    widths = [31 * mm, 17 * mm, 20 * mm, 22 * mm, 27 * mm, 26 * mm]    # the first column holds a whole receipt no.
    widths.append(width - sum(widths))
    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.8, RULE), ("INNERGRID", (0, 1), (-1, -1), 0.6, RULE),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, RULE), ("SPAN", (0, 0), (-1, 0)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    return t
