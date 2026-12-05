"""A4 dues notice (first or final) on the society's letterhead. It prints what was stored on the notice, so a reprint
never differs from what the member was sent. English only."""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.billing.services.bill_pdf import BAND, FRAME, S, _d, _inr, _p, rs_in_words, sign_off, society_header


def generate_notice_pdf(n, out, society) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=f"{out.stage_label} {n.notice_number}")
    width = A4[0] - 36 * mm
    final = n.stage == "final"
    story = list(society_header(society, width))
    story += [Spacer(1, 6 * mm), _p(f"{out.stage_label.upper()} — ARREARS OF MAINTENANCE CHARGES", "title"), Spacer(1, 4 * mm)]
    ref = Table([[_p(f"Ref. No.: {escape(n.notice_number)}"), _p(f"Date: {_d(n.issued_on)}", "cell_r")]],
                colWidths=[width * 0.6, width * 0.4])
    ref.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    story += [ref, Spacer(1, 4 * mm),
              _p("To,"), _p(f"<b>{escape(n.member_name or 'The Member')}</b>"), _p(f"Flat {escape(n.flat_label)}"),
              Spacer(1, 4 * mm)]
    body = (f"Our records show maintenance dues of <b>{escape(_inr(n.total_due))}</b> ({escape(rs_in_words(n.total_due))}) "
            f"outstanding against your flat as on {_d(n.issued_on)}, on the bills listed below.")
    story += [Paragraph(body, S["cell"]), Spacer(1, 3 * mm)]
    rows = [[_p("Invoice", "cell_b"), _p("For", "cell_b"), _p("Due date", "cell_b"), _p("Outstanding (Rs.)", "cell_rb")]]
    for b in out.bills:
        rows.append([_p(b.invoice_number), _p(b.month), _p(_d(b.due_date)), _p(_inr(b.outstanding), "cell_r")])
    rows.append([_p(""), _p(""), _p("Total", "cell_b"), _p(_inr(n.total_due), "cell_rb")])
    t = Table(rows, colWidths=[width * 0.22, width * 0.34, width * 0.18, width * 0.26], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), BAND), ("GRID", (0, 0), (-1, -1), 0.5, FRAME),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story += [t, Spacer(1, 4 * mm)]
    ask = (f"You are requested to pay the whole amount on or before <b>{_d(n.pay_by)}</b>. Interest on arrears is "
           "charged as per the society's bye-laws.")
    story += [Paragraph(ask, S["cell"]), Spacer(1, 2 * mm)]
    if final:
        story += [Paragraph("This is the <b>final notice</b>. If the dues are not paid by the date above, the matter will be "
                            "placed before the managing committee for action under the society's bye-laws and the law "
                            "applicable to it, without further notice.", S["cell"]), Spacer(1, 2 * mm)]
    story += [Paragraph("If you find it difficult to pay in one sum, you may apply to the committee, before that date, "
                        "to pay in instalments. If you have already paid, please send the details to the society "
                        "office so that the record can be corrected.", S["cell"]), Spacer(1, 8 * mm),
              sign_off(society.name if society else "Society", width, "Issued by the managing committee")]
    doc.build(story)
    return buf.getvalue()
