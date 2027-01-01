"""Create PDF meeting minutes with ReportLab."""

from __future__ import annotations

import os
import re
from html import escape
from pathlib import Path
from typing import Sequence

import arabic_reshaper
from bidi.algorithm import get_display
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from database.local_store import Meeting
from services.meeting_service import WorkflowError, is_approved
from speech.timestamps import format_timestamp

ACCENT = colors.HexColor("#4f46e5")
_ARABIC = re.compile("[\u0600-\u06ff]")


class PdfError(RuntimeError):
    """Raised when the PDF cannot be written."""


def _fonts() -> tuple[str, str]:
    """Register Arial, which contains Urdu letters, or fall back to Helvetica."""
    if "Minutes" in pdfmetrics.getRegisteredFontNames():
        return "Minutes", "Minutes-Bold"
    folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    try:
        pdfmetrics.registerFont(TTFont("Minutes-Bold", str(folder / "arialbd.ttf")))
        pdfmetrics.registerFont(TTFont("Minutes", str(folder / "arial.ttf")))
    except (TTFError, OSError):
        return "Helvetica", "Helvetica-Bold"
    return "Minutes", "Minutes-Bold"


def shape_text(text: str) -> str:
    """Join Urdu letters and order them for ReportLab, which does neither."""
    return get_display(arabic_reshaper.reshape(text)) if _ARABIC.search(text) else text


def generate_pdf(meeting: Meeting, path: Path) -> Path:
    """Write the current minutes to a PDF."""
    version = meeting.current
    if version is None:
        raise WorkflowError("Generate the minutes first.")
    minutes = version.minutes
    regular, bold = _fonts()
    body = ParagraphStyle("body", fontName=regular, fontSize=10, leading=14)
    small = ParagraphStyle("small", parent=body, fontSize=8, textColor=colors.HexColor("#64748b"))
    heading = ParagraphStyle(
        "heading", parent=body, fontName=bold, fontSize=12, textColor=ACCENT,
        spaceBefore=10, spaceAfter=4, keepWithNext=True,
    )
    title = ParagraphStyle("title", parent=body, fontName=bold, fontSize=18, leading=23)
    times = {segment.id: format_timestamp(segment.start) for segment in meeting.segments}

    def paragraph(text: str, style: ParagraphStyle = body) -> Paragraph:
        return Paragraph(escape(shape_text(text)), style)

    def cite(evidence: Sequence[int]) -> str:
        return ", ".join(times.get(i, f"invalid #{i}") for i in evidence) or "none"

    def table(rows: list[list[str]], widths: list[float]) -> Table:
        header = ParagraphStyle("header", parent=body, fontName=bold, textColor=colors.white)
        cells = [[paragraph(c, header if i == 0 else body) for c in row]
                 for i, row in enumerate(rows)]
        result = Table(cells, colWidths=[w * mm for w in widths], repeatRows=1)
        result.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        return result

    approved = is_approved(meeting)
    approval = (
        f"Approved on {meeting.approval.approved_at.astimezone():%d %B %Y, %H:%M}"
        if approved else "DRAFT - not approved"
    )
    story = [
        paragraph(meeting.title, title), Spacer(1, 4),
        paragraph(f"Date and time: {meeting.created_at.astimezone():%d %B %Y, %H:%M}"),
        paragraph(f"Duration: {format_timestamp(meeting.duration)}"),
        paragraph("Participants: " + (", ".join(meeting.participants) or "unspecified")),
        paragraph(f"Status: {approval}"),
        paragraph(f"Document version: {version.version}"),
    ]
    if meeting.is_demo:
        story.append(paragraph("SAMPLE DATA - this is not a real meeting."))
    story += [
        paragraph("Executive summary", heading), paragraph(minutes.summary),
        paragraph(f"Evidence: {cite(minutes.summary_evidence)}", small),
    ]

    def claims(name: str, items) -> None:
        story.append(paragraph(name, heading))
        if items:
            rows = [["Item", "Evidence"]] + [[i.text, cite(i.evidence)] for i in items]
            story.append(table(rows, [135, 35]))
        else:
            story.append(paragraph("None recorded."))

    claims("Key discussion points", minutes.discussion_points)
    claims("Decisions", minutes.decisions)
    story.append(paragraph("Action items", heading))
    if minutes.actions:
        rows = [["Task", "Responsible", "Deadline", "Evidence"]] + [
            [a.task, a.owner, a.deadline, cite(a.evidence)] for a in minutes.actions
        ]
        story.append(table(rows, [75, 35, 30, 30]))
    else:
        story.append(paragraph("None recorded."))
    claims("Conditions", minutes.conditions)
    claims("Suggestions", minutes.suggestions)
    story.append(paragraph("Open questions", heading))
    story += [paragraph(f"- {q}") for q in minutes.open_questions] or [paragraph("None recorded.")]
    story += [Spacer(1, 10), paragraph(
        "Evidence times refer to the original recording. These minutes were prepared with "
        "software assistance and should be checked against the recording.", small)]

    def footer(canvas, document) -> None:
        canvas.saveState()
        canvas.setFont(regular, 8)
        canvas.drawString(20 * mm, 10 * mm, "MeetMind AI" + ("" if approved else " - DRAFT"))
        canvas.drawRightString(190 * mm, 10 * mm, f"Page {document.page}")
        canvas.restoreState()

    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        SimpleDocTemplate(
            str(path), pagesize=A4, title=meeting.title, leftMargin=20 * mm,
            rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=20 * mm,
        ).build(story, onFirstPage=footer, onLaterPages=footer)
    except OSError as error:
        raise PdfError(f"Cannot write the PDF. Is it open elsewhere? {error}") from error
    return path
