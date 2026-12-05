"""A4 notice of a meeting on the society's letterhead. It prints the notice exactly as it was issued (the stored text),
so a reprint can never differ from what was served. English only: the text is generated in English."""
import re
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from app.modules.billing.services.bill_pdf import S, _p, society_header

_BODY = ParagraphStyle("notice_body", parent=S["cell"], fontSize=10.5, leading=16, alignment=TA_JUSTIFY)
_ITEM = ParagraphStyle("notice_item", parent=_BODY, leftIndent=9 * mm, firstLineIndent=-6 * mm, spaceAfter=2)
_SIGN = ParagraphStyle("notice_sign", parent=_BODY, alignment=0)
_ITEM_RE = re.compile(r"^(\d+)\.\s+(.*)$")


def generate_notice_pdf(notice, society) -> bytes:
    lines = notice.body.splitlines()
    soc = society.name if society else ""
    if lines and lines[0].strip() == soc:          # the letterhead already carries the society's name
        lines = lines[1:]
    while lines and not lines[0].strip():
        lines = lines[1:]

    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=f"Notice dated {notice.notice_date:%d-%m-%Y}")
    width = A4[0] - 36 * mm
    story = list(society_header(society, width))
    story.append(Spacer(1, 8 * mm))
    in_sign = False
    for raw in lines:
        line = raw.rstrip()
        if not line:
            story.append(Spacer(1, 3 * mm))
        elif line.startswith("NOTICE OF "):
            story.append(_p(line, "title"))
        elif line.startswith("By order of"):
            in_sign = True
            story += [Spacer(1, 6 * mm), Paragraph(escape(line), _SIGN)]
        elif in_sign:
            story.append(Paragraph(f"<b>{escape(line)}</b>", _SIGN))
        else:
            m = _ITEM_RE.match(line)
            story.append(Paragraph(f"{m.group(1)}.&nbsp;&nbsp;{escape(m.group(2))}", _ITEM) if m
                         else Paragraph(escape(line), _BODY))
    doc.build(story)
    return buf.getvalue()
