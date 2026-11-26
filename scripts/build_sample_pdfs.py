#!/usr/bin/env python3
"""Render the SOP/policy Markdown sources in docs/sources/ into the PDFs that get ingested.

Usage:
    python scripts/build_sample_pdfs.py            # docs/sources/*.md -> docs/sample/*.pdf

Supports the small Markdown subset the sources use: '#'/'##' headings, '-' and '1.' lists,
**bold**, and '<!-- pagebreak -->' markers. Each marker starts a new PDF page, so page numbers
in citations match the sources exactly. Requires reportlab (installed with the dev extra).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import ListFlowable, ListItem, PageBreak, Paragraph, SimpleDocTemplate, Spacer

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "sources"
OUT = ROOT / "docs" / "sample"

styles = getSampleStyleSheet()
TITLE = ParagraphStyle("t", parent=styles["Title"], alignment=TA_LEFT, fontSize=18, spaceAfter=6)
META = ParagraphStyle("m", parent=styles["Normal"], fontSize=8.5, textColor="#555555", spaceAfter=14)
H2 = ParagraphStyle("h2", parent=styles["Heading2"], fontSize=12.5, spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("b", parent=styles["Normal"], fontSize=10.5, leading=14.5, spaceAfter=6)


def inline(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)


def render(md_path: Path, pdf_path: Path) -> None:
    lines = md_path.read_text(encoding="utf-8").splitlines()
    title = next(line[2:].strip() for line in lines if line.startswith("# "))
    story, bullets, numbered = [], [], []

    def flush():
        nonlocal bullets, numbered
        for items, kind in ((bullets, "bullet"), (numbered, "1")):
            if items:
                story.append(
                    ListFlowable(
                        [ListItem(Paragraph(inline(t), BODY), leftIndent=14) for t in items],
                        bulletType=kind,
                        start="1" if kind == "1" else None,
                        leftIndent=14,
                        bulletFontSize=9,
                    )
                )
        bullets, numbered = [], []

    for raw in lines:
        line = raw.strip()
        if line == "<!-- pagebreak -->":
            flush()
            story.append(PageBreak())
        elif line.startswith("# "):
            flush()
            story.append(Paragraph(inline(line[2:]), TITLE))
        elif line.startswith("## "):
            flush()
            story.append(Paragraph(inline(line[3:]), H2))
        elif line.startswith("Document ID:"):
            story.append(Paragraph(inline(line), META))
        elif line.startswith("- "):
            bullets.append(line[2:])
        elif re.match(r"^\d+\. ", line):
            numbered.append(re.sub(r"^\d+\. ", "", line))
        elif line:
            flush()
            story.append(Paragraph(inline(line), BODY))
        else:
            flush()
    flush()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillGray(0.4)
        canvas.drawString(inch, 0.6 * inch, f"Serra Industrial Supply - {title} - Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        str(pdf_path),
        pagesize=LETTER,
        title=title,
        author="Serra Industrial Supply",
        subject="Internal procedure (fictional demo document)",
        leftMargin=inch,
        rightMargin=inch,
        topMargin=0.9 * inch,
        bottomMargin=inch,
    )
    story.append(Spacer(1, 1))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    sources = sorted(SRC.glob("*.md"))
    for md in sources:
        pdf = OUT / (md.stem + ".pdf")
        render(md, pdf)
        print(f"wrote {pdf.relative_to(ROOT)}")
    return 0 if sources else 1


if __name__ == "__main__":
    sys.exit(main())
