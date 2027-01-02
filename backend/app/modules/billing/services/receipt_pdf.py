"""
The receipt for a payment — a document of its own, never printed on the
maintenance bill. The model bye-laws require the society to issue a receipt
for every amount it receives from a member. It follows the society's own
receipt format, one A5 portrait sheet:

- the society, its address and Regn. No., and "Resident Copy";
- a dark band naming the receipt ("Maintenance Receipt", "Advance
  Maintenance Receipt", "Shifting Charges Receipt", …);
- receipt number and date, received with thanks from, flat and the period;
- the amount in figures and words, and what it was received towards;
- the payment mode as tick boxes, transaction / cheque number and remarks
  (bank, "Subject to Realisation of Cheque");
- the online-copy statement and a note, then the two signature lines, with a
  space for the revenue stamp above Rs. 5,000 (stamp law on money receipts).

Works for both payment records: PaymentReceipt (always against a bill) and
OnlinePaymentSubmission (the Record Payment form — on bill or on account).
A payment that was later reversed (cheque returned) or rejected prints
marked CANCELLED, with the reason.

Bank reconciliation is an internal step and never delays or changes the
receipt.
"""
from decimal import Decimal
from io import BytesIO
from typing import Optional, Union

from reportlab.graphics.shapes import Drawing, PolyLine
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import KeepInFrame, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

from app.modules.billing.models.billing import (
    MaintenanceBill, OnlinePaymentSubmission, PaymentMode, PaymentReceipt, ReconciliationStatus,
)
from app.modules.billing.services.bill_pdf import (
    BRAND_LINE, MODE_LABEL, _inr, flat_label, member_names, rs_in_words,
)

Payment = Union[PaymentReceipt, OnlinePaymentSubmission]

# A receipt for more than this carries a revenue stamp, signed across by the office bearer.
REVENUE_STAMP_ABOVE = Decimal("5000")

INK = colors.HexColor("#1F2933")        # text and the title band
GREY = colors.HexColor("#5F6B76")
LINE = colors.HexColor("#AEB9C4")       # field underlines and box borders
TINT = colors.HexColor("#F1F4F7")       # the amount and note boxes

_base = ParagraphStyle("r", fontName="Helvetica", fontSize=8.5, leading=11, textColor=INK)


def _style(name: str, **kw) -> ParagraphStyle:
    return ParagraphStyle(f"r_{name}", parent=_base, **kw)


R = {
    "text": _base,
    "society": _style("society", fontName="Helvetica-Bold", fontSize=9.5, leading=12, alignment=TA_CENTER),
    "address": _style("address", fontSize=7.5, leading=9.5, textColor=GREY, alignment=TA_CENTER),
    "badge": _style("badge", fontName="Helvetica-Bold", fontSize=7, leading=9, alignment=TA_CENTER),
    "title": _style("title", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=colors.white,
                    alignment=TA_CENTER),
    "label": _style("label", fontName="Helvetica-Bold"),
    "value": _style("value", fontName="Helvetica-Bold", fontSize=9),
    "caption": _style("caption", fontName="Helvetica-Bold", fontSize=7.5, textColor=GREY),
    "copy": _style("copy", fontName="Helvetica-Bold", fontSize=7.5, leading=10, alignment=TA_CENTER),
    "small": _style("small", fontSize=7, leading=9.5, textColor=GREY),
    "small_c": _style("small_c", fontSize=7, leading=9.5, textColor=GREY, alignment=TA_CENTER),
    "brand": _style("brand", fontSize=6.5, leading=8, textColor=GREY, alignment=TA_CENTER),
}

# The tick boxes, and the payment modes each one stands for
MODE_BOXES = [
    ("Cash", {PaymentMode.CASH}),
    ("GPay / UPI", {PaymentMode.UPI, PaymentMode.ONLINE_GATEWAY}),
    ("RTGS / NEFT", {PaymentMode.NEFT, PaymentMode.RTGS, PaymentMode.BANK_TRANSFER}),
    ("Cheque", {PaymentMode.CHEQUE}),
]


def payment_detail(p: Payment) -> str:
    """'Cheque No. 004512, UBI, Dahisar (E)' / 'UPI Ref. 4221…' / 'Cash'.
    The Record Payment form keeps a cheque's number in transaction_ref."""
    mode = MODE_LABEL.get(p.payment_mode, p.payment_mode.value.replace("_", " ").title())
    ref = getattr(p, "cheque_number", None) or p.transaction_ref
    detail = mode
    if ref and p.payment_mode == PaymentMode.CHEQUE:
        detail = f"{mode} No. {ref}"
    elif ref and p.payment_mode != PaymentMode.CASH:
        detail = f"{mode} Ref. {ref}"
    return ", ".join([detail] + ([p.bank_name] if p.bank_name else []))


def _set_off(p: Payment) -> list:
    """[(bill, amount)] a recorded payment was set off against."""
    if isinstance(p, OnlinePaymentSubmission):
        return [(a.bill, a.amount) for a in p.allocations if a.released_at is None and a.bill is not None]
    return [(p.bill, p.amount)] if p.bill is not None else []


def _months(start, end) -> str:
    """'Sep 2026 - Nov 2026', or 'Jul 2026' for a single month."""
    first, last = start.strftime("%b %Y"), end.strftime("%b %Y")
    return first if first == last else f"{first} - {last}"


def _period(bills: list) -> str:
    """The months the bills paid for cover, first to last."""
    spans = []
    for bill in bills:
        cycle = bill.cycle
        start = bill.period_start or (cycle.cycle_start if cycle else bill.bill_date)
        end = bill.period_end or (cycle.cycle_end if cycle else bill.bill_date)
        spans.append((start, end))
    return _months(min(s for s, _ in spans), max(e for _, e in spans)) if spans else ""


def _wording(p: Payment) -> tuple:
    """(title, what it was received towards, the note) for a maintenance payment."""
    set_off = _set_off(p)
    bills = [b for b, _ in set_off] or ([p.bill] if p.bill is not None else [])
    if bills:
        left = Decimal(p.amount) - sum((Decimal(a) for _, a in set_off), Decimal(0)) if set_off else Decimal(0)
        if len(bills) == 1 and left <= 0:
            towards = f"MAINTENANCE CHARGES - Bill No. {bills[0].invoice_number}"
        else:
            parts = [f"Bill No. {b.invoice_number} (Rs. {_inr(a)})" for b, a in set_off]
            if left > 0:
                parts.append(f"Advance (Rs. {_inr(left)})")
            towards = "MAINTENANCE CHARGES - " + ", ".join(parts)
        note = ("Amount received towards Society Maintenance Charges and credited to the member's "
                "maintenance account.")
        if left > 0:
            note += " The advance is adjusted against future maintenance dues."
        return "MAINTENANCE RECEIPT", towards, note

    purpose = getattr(p, "purpose", None)
    head = purpose.value.replace("_", " ").title() if purpose is not None else "Maintenance"
    if getattr(p, "is_advance", False) or head == "Maintenance":
        return ("ADVANCE MAINTENANCE RECEIPT", "ADVANCE MAINTENANCE CHARGES - RECEIVED ON ACCOUNT",
                "Amount received in advance on account of Society Maintenance Charges and credited to the "
                "member's maintenance account for adjustment against future maintenance dues.")
    return (f"{head.upper()} RECEIPT", f"{head.upper()} CHARGES - RECEIVED ON ACCOUNT",
            f"Amount received on account of {head} Charges, to be adjusted against the member's bills.")


def _cancelled(p: Payment) -> Optional[str]:
    if getattr(p, "cancel_mark", None):
        return p.cancel_mark
    if isinstance(p, PaymentReceipt) and p.is_reversed:
        return p.reversed_reason or "Payment reversed"
    if isinstance(p, OnlinePaymentSubmission) and (
            p.status == ReconciliationStatus.REJECTED or not p.is_active):
        return p.review_notes or "Payment rejected"
    return None


def _p(text, style: str = "text") -> Paragraph:
    return Paragraph(escape(str(text)), R[style])


def _table(data, widths, *style, heights=None) -> Table:
    t = Table(data, colWidths=widths, rowHeights=heights)
    t.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ("VALIGN", (0, 0), (-1, -1), "BOTTOM"), *style,
    ]))
    return t


def _fields(width: float, *pairs) -> Table:
    """A line of 'Label ______' fields: (label, value, label width, value width or None for the rest)."""
    data, widths, lines = [], [], []
    rest = width - sum(lw + (vw or 0) for _, _, lw, vw in pairs)
    for label, value, label_w, value_w in pairs:
        lines.append(("LINEBELOW", (len(data) + 1, 0), (len(data) + 1, 0), 0.8, LINE))
        data += [_p(label, "label"), _p(value, "value")]
        widths += [label_w, value_w or rest]
    return _table([data], widths, *lines)


def _boxed(content, width: float, *style, fill=None) -> Table:
    return _table(content, [width], ("BOX", (0, 0), (-1, -1), 0.8, LINE), ("ROUNDEDCORNERS", [4, 4, 4, 4]),
                  ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                  *([("BACKGROUND", (0, 0), (-1, -1), fill)] if fill else []), *style)


def _tick(on: bool) -> Table:
    mark = ""
    if on:      # drawn, so it looks the same in every PDF reader
        mark = Drawing(3 * mm, 3 * mm)
        mark.add(PolyLine([0.2 * mm, 1.5 * mm, 1.1 * mm, 0.5 * mm, 2.9 * mm, 2.8 * mm], strokeColor=INK,
                          strokeWidth=1.4))
    return _table([[mark]], [4 * mm], ("BOX", (0, 0), (-1, -1), 0.8, GREY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                  ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("LEFTPADDING", (0, 0), (-1, -1), 0.5 * mm), heights=[4 * mm])


def _letterhead(society, width: float) -> Table:
    name = society.name if society else "Society"
    address = ", ".join(x for x in [
        (society.address or "").strip() if society else "", society.city if society else None,
        society.state if society else None] if x)
    if society and society.pincode:
        address = f"{address} - {society.pincode}".strip(" -")
    lines = [[_p(name.upper(), "society")]]
    if address:
        lines.append([_p(address, "address")])
    if society and society.registration_number:
        lines.append([_p(f"Regn. No.: {society.registration_number}", "address")])
    badge_w = 30 * mm
    badge = _table([[_p("RESIDENT COPY", "badge")]], [badge_w - 4], ("BOX", (0, 0), (-1, -1), 1, LINE),
                   ("ROUNDEDCORNERS", [4, 4, 4, 4]), ("BACKGROUND", (0, 0), (-1, -1), TINT),
                   ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5))
    return _table([[_table(lines, [width - badge_w]), badge]], [width - badge_w, badge_w],
                  ("VALIGN", (0, 0), (-1, -1), "TOP"), ("RIGHTPADDING", (0, 0), (-1, -1), 0))


def _frame(canvas, doc) -> None:
    """The border round the sheet."""
    canvas.saveState()
    canvas.setStrokeColor(INK)
    canvas.setLineWidth(1.2)
    canvas.rect(6 * mm, 6 * mm, A5[0] - 12 * mm, A5[1] - 12 * mm)
    canvas.restoreState()


def generate_payment_receipt_pdf(p: Payment, *, compress: bool = True) -> bytes:
    set_off = _set_off(p)
    bill = set_off[0][0] if set_off else p.bill
    flat = p.flat or (bill.flat if bill else None)
    society = p.society
    society_name = society.name if society else "Society"

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A5, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=8 * mm,
        title=f"Receipt {p.receipt_number}", author=society_name, pageCompression=1 if compress else 0,
    )
    width = doc.width - 12      # less the frame's padding

    # A payment kept outside billing (a shifting charge) brings its own title, payer and wording
    own_title = getattr(p, "title", None)
    title, towards, note = (own_title, p.towards, p.note) if own_title else _wording(p)
    payer = getattr(p, "payer_name", None) or " & ".join(member_names(flat, bill.resident if bill else None))
    flat_no = flat_label(flat)
    bills = [b for b, _ in set_off] or ([bill] if bill else [])
    period_label, period = getattr(p, "period_field", None) or ("Bill Period", _period(bills))
    cheque = p.payment_mode == PaymentMode.CHEQUE
    ref = getattr(p, "cheque_number", None) or p.transaction_ref
    cancelled = _cancelled(p)

    band = _boxed([[_p(title, "title")]], width, ("BACKGROUND", (0, 0), (-1, -1), INK),
                  ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 8))
    story: list = [_letterhead(society, width), Spacer(1, 5 * mm), band]
    if cancelled:
        story.append(Paragraph(f"<font color='#B91C1C'><b>CANCELLED:</b> {escape(cancelled)}</font>", R["copy"]))
    elif getattr(p, "posting_mark", None):
        story.append(Paragraph(f"<font color='#B45309'><b>{escape(p.posting_mark)}</b></font>", R["copy"]))

    gap = Spacer(1, 3.5 * mm)
    story += [gap, _fields(width, ("Receipt No.", p.receipt_number, 22 * mm, 55 * mm),
                           ("Date", p.payment_date.strftime("%d/%m/%Y"), 13 * mm, None)),
              gap, _fields(width, ("Received with thanks from", payer, 42 * mm, None))]
    second = [("Flat No.", flat_no, 16 * mm, 32 * mm if period else None)]
    if period:
        second.append((period_label, period, 27 * mm, None))
    story += [gap, _fields(width, *second), gap]

    amount = _inr(p.amount).removesuffix(".00")
    half = (width - 16) * 0.36
    figures = _table([[_p("AMOUNT (Rs.)", "caption"), _p("AMOUNT IN WORDS", "caption")],
                      [Paragraph(f"<font size='11'>Rs. {escape(amount)}</font>", R["value"]),
                       _p(rs_in_words(p.amount).replace("Rs.", "Rupees", 1).removesuffix(" only.") + " Only")]],
                     [half, width - 16 - half])
    story.append(_boxed([[figures]], width, fill=TINT))
    story += [gap, _table([[_p("TOWARDS", "label"), _p(towards)]], [22 * mm, width - 22 * mm],
                          ("VALIGN", (0, 0), (-1, -1), "TOP"))]

    boxes = []
    for label, modes in MODE_BOXES:
        boxes += [_tick(p.payment_mode in modes), _p(label)]
    story += [gap, _p("PAYMENT MODE", "label"), Spacer(1, 2 * mm),
              _table([boxes], [6 * mm, width / 4 - 6 * mm] * 4, ("VALIGN", (0, 0), (-1, -1), "MIDDLE"))]
    number = ref if ref and p.payment_mode != PaymentMode.CASH else ""
    story += [gap, _fields(width, ("Transaction / Cheque No.", number or "-", 42 * mm, None))]
    remarks = [x for x in [p.bank_name, *getattr(p, "remarks", ()),
                           "Subject to Realisation of Cheque" if cheque else None] if x]
    story += [gap, _fields(width, ("Remarks", "  |  ".join(remarks) or "-", 22 * mm, None))]

    story.append(Spacer(1, 13 * mm))
    story.append(_boxed([
        [_p(f"ONLINE COPY – computer-generated receipt issued by {society_name}", "copy")],
        [_p("The signed and stamped Society Copy of this receipt is kept in the society office records.", "small_c")],
    ], width))
    story.append(Spacer(1, 1.5 * mm))
    story.append(_boxed([[_table([[_p("NOTE", "caption"), _p(note, "small")]], [13 * mm, width - 16 - 13 * mm],
                                 ("VALIGN", (0, 0), (-1, -1), "TOP"))]], width, fill=TINT))

    stamp = ""
    if not cancelled and Decimal(p.amount) > REVENUE_STAMP_ABOVE:
        stamp = _table([[_p("Revenue Stamp", "small_c")]], [20 * mm], ("BOX", (0, 0), (-1, -1), 0.6, GREY),
                       ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                       heights=[15 * mm])
    line_w = width * 0.36
    story.append(Spacer(1, 2 * mm))
    story.append(_table(
        [["", stamp, ""], [_p("Receiver / Office", "small_c"), "", _p("Authorised Signature", "small_c")]],
        [line_w, width - 2 * line_w, line_w],
        ("LINEABOVE", (0, 1), (0, 1), 0.8, GREY), ("LINEABOVE", (2, 1), (2, 1), 0.8, GREY),
        ("ALIGN", (1, 0), (1, 0), "CENTER"), heights=[16 * mm, None]))
    story += [Spacer(1, 2 * mm), _p(BRAND_LINE, "brand")]

    # one sheet: a long name or many bills shrink the whole rather than spill to a second page
    doc.build([KeepInFrame(width, doc.height - 12, story, mode="shrink", hAlign="CENTER", vAlign="TOP")],
              onFirstPage=_frame)
    return buf.getvalue()
