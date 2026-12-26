"""A billing cycle's bills as an Excel sheet: what each flat was billed, has paid and still owes."""
from io import BytesIO

from app.modules.billing.services.bill_pdf import flat_label, member_name

HEADERS = ["Cycle Name", "Flat No", "Resident Name", "Total", "Paid", "Outstanding"]


def render_cycle_bills_xlsx(cycle_name: str, bills: list) -> bytes:
    """`bills` in the order they are to be listed. Amounts are numbers, with a totals row below them."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Bills"

    def put(row: int, col: int, value, *, bold=False):
        cell = ws.cell(row=row, column=col, value=value)
        if isinstance(value, str):
            cell.data_type = "s"          # always text: a name starting with = + - @ must not become a formula
        else:
            cell.number_format = "#,##0.00"
        if bold:
            cell.font = Font(bold=True)
        return cell

    for col, header in enumerate(HEADERS, 1):
        put(1, col, header, bold=True).fill = PatternFill("solid", fgColor="EDEDED")
    for row, bill in enumerate(bills, 2):
        values = [cycle_name, flat_label(bill.flat), member_name(bill.flat, bill.resident),
                  float(bill.total_amount), float(bill.paid_amount), float(bill.outstanding)]
        for col, value in enumerate(values, 1):
            put(row, col, value)
    end = len(bills) + 2
    put(end, 1, "Total", bold=True)
    for col, attr in enumerate(("total_amount", "paid_amount", "outstanding"), 4):
        put(end, col, float(sum(getattr(b, attr) for b in bills)), bold=True)
    for letter, width in zip("ABCDEF", (30, 14, 34, 14, 14, 14)):
        ws.column_dimensions[letter].width = width
    ws.freeze_panes = "A2"

    out = BytesIO()
    wb.save(out)
    return out.getvalue()
