"""The cheque register on the society's letterhead, landscape."""
from io import BytesIO

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.billing.services.bill_pdf import BAND, FRAME, _d, _inr, _p, society_header


def generate_register_pdf(reg, society, status=None) -> bytes:
    buf = BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title="Cheque register")
    width = page[0] - 24 * mm
    kind = "ISSUED" if reg.direction == "issued" else "RECEIVED"
    story = list(society_header(society, width))
    story += [Spacer(1, 4 * mm), _p(f"CHEQUES {kind} AS AT {_d(reg.as_of)}", "title"), Spacer(1, 3 * mm)]
    party = "Paid to" if reg.direction == "issued" else "Received from"
    head = ["Sr", "Cheque no.", "Date", "Bank", party, "Purpose", "Amount", "Status", "Status date"]
    rows = [[_p(h, "cell_b") for h in head]]
    for i, r in enumerate(reg.rows, 1):
        state = r.status_label + (" (post-dated)" if r.post_dated else " (stale)" if r.stale else "")
        rows.append([_p(i), _p(r.cheque_number), _p(_d(r.cheque_date)), _p(r.bank_name), _p(r.party_name), _p(r.purpose or "-"),
                     _p(_inr(r.amount), "cell_r"), _p(state), _p(_d(r.status_date) if r.status_date else "-")])
    rows.append([_p(""), _p("Total", "cell_b"), _p(""), _p(""), _p(""), _p(""),
                 _p(_inr(sum(r.amount for r in reg.rows)), "cell_rb"), _p(""), _p("")])
    w = [0.04, 0.09, 0.08, 0.14, 0.18, 0.15, 0.11, 0.12, 0.09]
    tab = Table(rows, colWidths=[width * x for x in w], repeatRows=1)
    tab.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), BAND), ("GRID", (0, 0), (-1, -1), 0.5, FRAME), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(tab)
    doc.build(story)
    return buf.getvalue()
