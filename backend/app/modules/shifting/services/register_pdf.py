"""The shifting register on landscape A4. It carries more columns than fit side by side, so related values share a cell,
one above the other; Excel and CSV keep them in separate columns. The society is on the letterhead."""
from xml.sax.saxutils import escape

from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer

from app.modules.accounts.services.documents_pdf import P, _grid, _p
from app.modules.accounts.services.registers_pdf import _build

# (heading, the keys stacked in the cell, width in mm — 0 takes the rest, right-aligned?)
_COLUMNS = (
    ("Request / Requested", ("request_no", "request_date"), 32, False),
    ("Shifting", ("shifting_date",), 20, False),
    ("Flat", ("wing", "flat_no"), 22, False),
    ("Owner / Tenant", ("owner", "tenant"), 0, False),
    ("Type / Ledger", ("type", "ledger"), 40, False),
    ("Amount Rs.", ("amount",), 20, True),
    ("Receipt / Date", ("receipt_no", "receipt_date"), 34, False),
    ("Mode / Reference", ("mode", "reference"), 30, False),
    ("Status / Bill", ("status", "bill_no"), 34, False),
)


def _cell(row: dict, keys, style: str) -> Paragraph:
    return Paragraph("<br/>".join(escape(str(row[k])) for k in keys if row.get(k)), P[style])


def render_shifting_register_pdf(reg: dict, society) -> bytes:
    def parts(width):
        rest = width - sum(w for _h, _k, w, _r in _COLUMNS) * mm
        widths = [w * mm if w else rest for _h, _k, w, _r in _COLUMNS]
        body = [[_p(h, "th_r" if right else "th") for h, _k, _w, right in _COLUMNS]]
        spans = []
        for row in reg["rows"]:
            if row.get("is_total"):
                # the label runs across the columns before the amount
                spans.append(("SPAN", (0, len(body)), (4, len(body))))
                body.append([_p(row["request_no"], "td_b"), "", "", "", "", _p(row["amount"], "td_rb"), "", "", ""])
            else:
                body.append([_cell(row, keys, "td_r" if right else "td") for _h, keys, _w, right in _COLUMNS])
        if not reg["rows"]:
            body.append([_p("Nothing to show.", "note")] + [""] * (len(_COLUMNS) - 1))
        out = [_grid(body, widths, extra=spans), Spacer(1, 4 * mm)]
        out.append(_p("   ·   ".join(f"{t['label']}: {t['value']}" for t in reg["totals"]), "td_b"))
        return out

    return _build(reg["title"], reg["subtitle"], society, parts)
