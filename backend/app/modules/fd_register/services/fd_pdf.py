"""The fixed deposit register on the society's letterhead, landscape, as at a date."""
from io import BytesIO

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.billing.services.bill_pdf import BAND, FRAME, _d, _inr, _p, society_header


def generate_register_pdf(reg, society) -> bytes:
    buf = BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title="Fixed deposit register")
    width = page[0] - 24 * mm
    story = list(society_header(society, width))
    story += [Spacer(1, 4 * mm), _p(f"FIXED DEPOSIT REGISTER AS AT {_d(reg.as_of)}", "title"), Spacer(1, 3 * mm)]
    head = ["Sr", "Bank / branch", "FD no.", "Fund", "Start", "Maturity", "Rate %", "Principal", "Interest earned to date", "Maturity value", "Status"]
    rows = [[_p(h, "cell_b") for h in head]]
    for i, r in enumerate(reg.rows, 1):
        bank = r.bank_name + (f", {r.branch}" if r.branch else "")
        rows.append([_p(i), _p(bank), _p(r.fd_number), _p(r.purpose or "-"), _p(_d(r.start_date)), _p(_d(r.maturity_date)),
                     _p(f"{r.rate_pct:g}", "cell_r"), _p(_inr(r.principal), "cell_r"), _p(_inr(r.accrued_interest), "cell_r"),
                     _p(_inr(r.maturity_value), "cell_r"), _p(r.status_label)])
    t = reg.totals
    rows.append([_p(""), _p("Total of deposits held", "cell_b"), _p(""), _p(""), _p(""), _p(""), _p(""),
                 _p(_inr(t.principal), "cell_rb"), _p(_inr(t.accrued_interest), "cell_rb"), _p(_inr(t.maturity_value), "cell_rb"), _p("")])
    w = [0.04, 0.18, 0.1, 0.1, 0.07, 0.07, 0.05, 0.1, 0.1, 0.1, 0.09]
    tab = Table(rows, colWidths=[width * x for x in w], repeatRows=1)
    tab.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), BAND), ("GRID", (0, 0), (-1, -1), 0.5, FRAME), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story.append(tab)
    doc.build(story)
    return buf.getvalue()
