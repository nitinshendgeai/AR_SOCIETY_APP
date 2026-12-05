"""A4 payslip on the society's letterhead. It prints the figures stored on the payslip, so a reprint never differs from
what was finalized. English only."""
import calendar
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.billing.services.bill_pdf import (
    BAND, FRAME, S, _d, _inr, _kv, _p, rs_in_words, sign_off, society_header,
)
from app.modules.payroll.models.payroll import PAY_MODE_LABELS

MONTHS = list(calendar.month_name)


def _num(v) -> str:
    return f"{float(v or 0):g}"


def generate_payslip_pdf(run, payslip, society) -> bytes:
    p = payslip
    buf = BytesIO()
    month = f"{MONTHS[run.month]} {run.year}"
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=f"Payslip {month} {p.staff_name}")
    width = A4[0] - 36 * mm
    story = list(society_header(society, width))
    story += [Spacer(1, 6 * mm), _p(f"PAYSLIP FOR {month.upper()}", "title"), Spacer(1, 5 * mm)]

    who = _kv([
        ("Name", escape(p.staff_name)),
        ("Employee code", escape(p.employee_code or "-")),
    ], (width * 0.2, width * 0.3))
    days = _kv([
        ("Days paid", f"{_num(p.paid_days)} of {p.working_days}"),
        ("Overtime", f"{_num(p.overtime_hours)} hours" if p.overtime_hours else "-"),
    ], (width * 0.2, width * 0.3))
    head = Table([[who, days]], colWidths=[width / 2, width / 2])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [head, Spacer(1, 4 * mm)]

    earn = [("Basic", p.basic), ("HRA", p.hra), ("Conveyance", p.conveyance), ("Medical", p.medical),
            ("Special allowance", p.special), ("Shift allowance", p.shift_allowance),
            ("Overtime", p.overtime_pay), ("Bonus", p.bonus)]
    earn = [(k, v) for k, v in earn if v and v > 0]
    ded = [("Provident fund", p.pf_employee), ("ESI", p.esi_employee), ("TDS", p.tds),
           ("Advance recovery", p.advance_recovery), ("Other deduction", p.other_deduction)]
    ded = [(k, v) for k, v in ded if v and v > 0]
    rows = [[_p("EARNINGS", "cell_b"), _p("Rs.", "cell_rb"), _p("DEDUCTIONS", "cell_b"), _p("Rs.", "cell_rb")]]
    for i in range(max(len(earn), len(ded), 1)):
        e = earn[i] if i < len(earn) else ("", None)
        d = ded[i] if i < len(ded) else ("", None)
        rows.append([_p(e[0]), _p(_inr(e[1]) if e[1] is not None else "", "cell_r"),
                     _p(d[0]), _p(_inr(d[1]) if d[1] is not None else "", "cell_r")])
    rows.append([_p("Gross pay", "cell_b"), _p(_inr(p.gross), "cell_rb"),
                 _p("Total deductions", "cell_b"), _p(_inr(p.total_deductions), "cell_rb")])
    tab = Table(rows, colWidths=[width * 0.3, width * 0.2, width * 0.3, width * 0.2])
    tab.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BAND), ("BACKGROUND", (0, -1), (-1, -1), BAND),
        ("BOX", (0, 0), (-1, -1), 0.8, FRAME), ("LINEAFTER", (1, 0), (1, -1), 0.8, FRAME),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story += [tab, Spacer(1, 4 * mm)]

    net = Table([[_p("NET PAY", "cell_b"), _p(f"Rs. {_inr(p.net)}", "cell_rb")]], colWidths=[width * 0.5, width * 0.5])
    net.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1.2, FRAME), ("TOPPADDING", (0, 0), (-1, -1), 6),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story += [net, Spacer(1, 2 * mm), _p(rs_in_words(p.net), "note"), Spacer(1, 4 * mm)]

    if p.paid_on:
        mode = PAY_MODE_LABELS.get(p.pay_mode or "", p.pay_mode or "")
        ref = f", ref. {p.pay_reference}" if p.pay_reference else ""
        story.append(_p(f"Paid on {_d(p.paid_on)}{' by ' + mode if mode else ''}{ref}.", "note"))
    else:
        story.append(_p("Not yet paid.", "note"))
    if (p.pf_employer or 0) > 0 or (p.esi_employer or 0) > 0:
        story.append(_p(f"Employer contributions (not deducted from pay): PF Rs. {_inr(p.pf_employer)}, "
                        f"ESI Rs. {_inr(p.esi_employer)}.", "small"))
    if p.adjustment_note:
        story.append(_p(f"Note: {p.adjustment_note}", "small"))
    story += [Spacer(1, 14 * mm),
              sign_off(society.name if society else "Society", width, "This is a computer-generated payslip.")]
    doc.build(story)
    return buf.getvalue()
