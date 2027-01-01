"""The rented parking register as a printout (PDF) and as a spreadsheet (Excel)."""
from io import BytesIO
from typing import List
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.modules.billing.services.bill_pdf import S, society_header

HEADINGS = ["Sr.", "Owner wing", "Owner flat", "Owner name", "Renter wing", "Renter flat", "Renter name",
            "Parking no.", "Rent per month", "From", "To", "Status"]


def _day(value) -> str:
    return value.strftime("%d-%b-%Y") if value else "-"


def _cells(i: int, r: dict) -> list:
    return [i, r["owner_wing"], r["owner_flat"], r["owner_name"] or "", r["renter_wing"], r["renter_flat"],
            r["renter_name"] or "", r["parking_number"] or "", r["monthly_rent"], _day(r["start_date"]),
            _day(r["end_date"]), r["status"].title()]


def render_parking_rent_pdf(rows: List[dict], society, *, compress: bool = True) -> bytes:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm,
                            bottomMargin=10 * mm, title="Rented Parking Register",
                            pageCompression=1 if compress else 0)
    widths = [w * mm for w in (9, 22, 18, 42, 22, 18, 42, 20, 24, 22, 22, 16)]
    table = [[Paragraph(f"<b>{h}</b>", S["small"]) for h in HEADINGS]]
    for i, r in enumerate(rows, 1):
        cells = _cells(i, r)
        cells[8] = f"{r['monthly_rent']:,.2f}"
        table.append([Paragraph(escape(str(c)), S["small"]) for c in cells])
    t = Table(table, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#D9D9D9"))]))
    story = [*society_header(society, doc.width), Spacer(1, 3 * mm),
             Paragraph("<b>Rented Parking Register</b>", S["cell"]), Spacer(1, 2 * mm),
             t if rows else Paragraph("No entries.", S["cell"])]
    doc.build(story)
    return buf.getvalue()


def render_parking_rent_xlsx(rows: List[dict], society) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Rented parking"
    ws.append([society.name if society else "Society"])
    ws.append(["Rented Parking Register"])
    ws.append(HEADINGS)
    ws["A1"].font = ws["A2"].font = Font(bold=True)
    for cell in ws[3]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9D9D9")
        cell.alignment = Alignment(wrap_text=True)
    for i, r in enumerate(rows, 1):
        ws.append(_cells(i, r))
        for cell in ws[ws.max_row]:
            # Names and notes are typed by people: never let one run as a formula.
            if isinstance(cell.value, str):
                cell.data_type = "s"
        ws.cell(ws.max_row, 9).number_format = "#,##0.00"
    for i, width in enumerate((6, 14, 11, 28, 14, 11, 28, 13, 15, 13, 13, 11), 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "A4"
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
