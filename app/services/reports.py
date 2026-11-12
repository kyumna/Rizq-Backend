"""Monthly PDF report (reportlab)."""
import calendar
import io
from datetime import datetime, timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.models.user.model import User

SAGE = colors.HexColor("#3C5A45")
PAPER = colors.HexColor("#F4F1EA")
INK = colors.HexColor("#1F2A23")
MUTED = colors.HexColor("#6B7568")


def money(v: float, currency: str) -> str:
    return f"{currency} {v:,.0f}"


def build_monthly_pdf(
    user: User, summary: dict, breakdown: list[dict], expenses: list, incomes: list, zakat: dict | None = None
) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
        title=f"Rizq report {calendar.month_name[summary['month']]} {summary['year']}", author="Rizq",
    )
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=22, textColor=SAGE, alignment=0, spaceAfter=2)
    sub = ParagraphStyle("sub", parent=ss["Normal"], fontSize=10, textColor=MUTED, spaceAfter=10)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=13, textColor=INK, spaceBefore=12, spaceAfter=4)
    body = ParagraphStyle("body", parent=ss["Normal"], fontSize=10, textColor=INK)

    cur = user.currency
    month_label = f"{calendar.month_name[summary['month']]} {summary['year']}"
    story = [
        Paragraph("Rizq", h1),
        Paragraph(f"Monthly report for {user.full_name} &middot; {month_label}", sub),
    ]

    kpi = [
        ["Income", "Expenses", "Saved this month", "Total savings"],
        [
            money(summary["total_income"], cur), money(summary["total_expenses"], cur),
            money(summary["monthly_savings"], cur), money(summary["cumulative_savings"], cur),
        ],
    ]
    t = Table(kpi, colWidths=[43 * mm] * 4)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PAPER),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED), ("FONTSIZE", (0, 0), (-1, 0), 8),
        ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"), ("FONTSIZE", (0, 1), (-1, 1), 12),
        ("TEXTCOLOR", (0, 1), (-1, 1), SAGE),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#D9D4C5")),
    ]))
    story += [t]

    story.append(Paragraph("Where the money went", h2))
    if breakdown:
        total = sum(b["amount"] for b in breakdown) or 1
        rows = [["Category", "Amount", "Share"]] + [
            [b["category"], money(b["amount"], cur), f"{b['amount'] / total * 100:.0f}%"] for b in breakdown
        ]
        bt = Table(rows, colWidths=[70 * mm, 55 * mm, 40 * mm])
        bt.setStyle(_grid())
        story.append(bt)
    else:
        story.append(Paragraph("No expenses recorded this month.", body))

    story.append(Paragraph("Income", h2))
    if incomes:
        rows = [["Date", "Source", "Note", "Amount"]] + [
            [i.date.isoformat(), i.source, (i.description or "")[:38], money(float(i.amount), cur)] for i in incomes
        ]
        it = Table(rows, colWidths=[28 * mm, 35 * mm, 60 * mm, 42 * mm], repeatRows=1)
        it.setStyle(_grid(right_col=3))
        story.append(it)
    else:
        story.append(Paragraph("No income recorded this month.", body))

    story.append(Paragraph("Expenses", h2))
    if expenses:
        rows = [["Date", "Category", "Note", "Amount"]] + [
            [e.date.isoformat(), e.category, (e.description or "")[:38], money(float(e.amount), cur)] for e in expenses
        ]
        et = Table(rows, colWidths=[28 * mm, 35 * mm, 60 * mm, 42 * mm], repeatRows=1)
        et.setStyle(_grid(right_col=3))
        story.append(et)
    else:
        story.append(Paragraph("No expenses recorded this month.", body))

    if zakat:
        story.append(Paragraph("Zakat", h2))
        lines = [
            f"Nisab ({zakat['nisab_standard']}): {money(zakat['nisab_value'], cur)}",
            f"Zakatable wealth: {money(zakat['wealth'], cur)}",
            f"Estimated zakat (2.5%): {money(zakat['zakat_estimate'], cur)}",
        ]
        if zakat.get("days_remaining") is not None:
            lines.append(f"Hawl: {zakat['days_elapsed']} of {zakat['hawl_days']} days, {zakat['days_remaining']} remaining")
        for ln in lines:
            story.append(Paragraph(ln, body))

    story += [
        Spacer(1, 10),
        Paragraph(
            f"Generated {datetime.now(timezone.utc):%d %b %Y} by Rizq. Zakat figures are estimates; "
            "please confirm with a qualified scholar.", ParagraphStyle("f", parent=body, fontSize=8, textColor=MUTED),
        ),
    ]
    doc.build(story)
    return buf.getvalue()


def _grid(right_col: int | None = None) -> TableStyle:
    cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), SAGE), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER]),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#E3DECF")),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    cmds.append(("ALIGN", (right_col if right_col is not None else 1, 0), (right_col if right_col is not None else 1, -1), "RIGHT"))
    return TableStyle(cmds)
