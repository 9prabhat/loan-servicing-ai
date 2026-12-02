"""Render a card payload as a PDF with fpdf2. Rendered on request, never stored. Core PDF fonts are
Latin-1, so the rupee sign is written as "Rs." in the document."""

from __future__ import annotations

from fpdf import FPDF

from ..clock import now

REPL = {"₹": "Rs. ", "•": "*", "–": "-", "—": "-", "’": "'", "‘": "'", "“": '"', "”": '"', "·": "-", "…": "..."}


def _t(x) -> str:
    s = "" if x is None else str(x)
    for a, b in REPL.items():
        s = s.replace(a, b)
    return s.encode("latin-1", "replace").decode("latin-1")


def render_card_pdf(card: dict, *, customer_name: str | None = None, lender: str = "Loan Services") -> bytes:
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 9, _t(lender), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(90, 90, 90)
    pdf.cell(0, 5, _t(f"Generated {now():%d %b %Y %H:%M} UTC" + (f" for {customer_name}" if customer_name else "")),
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("Helvetica", "B", 13)
    pdf.multi_cell(0, 7, _t(card.get("title")), new_x="LMARGIN", new_y="NEXT")
    if card.get("subtitle"):
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 6, _t(card["subtitle"]), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    rows = card.get("rows") or []
    if rows:
        pdf.set_font("Helvetica", "", 10)
        with pdf.table(col_widths=(60, 110), text_align=("LEFT", "RIGHT"), first_row_as_headings=False) as t:
            for k, v in rows:
                r = t.row()
                r.cell(_t(k))
                r.cell(_t(v))
        pdf.ln(3)
    table = card.get("table")
    if table and table.get("rows"):
        cols = table["columns"]
        pdf.set_font("Helvetica", "", 8)
        with pdf.table(text_align="RIGHT", line_height=5) as t:
            h = t.row()
            for c in cols:
                h.cell(_t(c))
            for row in table["rows"]:
                r = t.row()
                for v in row:
                    r.cell(_t(v))
    if card.get("note"):
        pdf.ln(3)
        pdf.set_font("Helvetica", "I", 9)
        pdf.multi_cell(0, 5, _t(card["note"]), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(110, 110, 110)
    pdf.multi_cell(0, 4, _t("Figures are computed from the loan record on the date shown. A foreclosure quote is valid until "
                            "the date stated. This is a system-generated document from a demonstration environment."))
    return bytes(pdf.output())
