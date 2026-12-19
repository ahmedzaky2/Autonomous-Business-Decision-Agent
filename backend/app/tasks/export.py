from __future__ import annotations

import json
from io import BytesIO
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


def export_task_result(output: dict[str, Any], *, title: str) -> bytes:
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, title=title)
    styles = getSampleStyleSheet()
    story = [
        Paragraph(title, styles["Title"]),
        Paragraph("Decision support only. This export contains validated structured output.", styles["Italic"]),
        Spacer(1, 0.2 * inch),
        Paragraph("Executive summary", styles["Heading2"]),
        Paragraph(str(output.get("executive_summary") or ""), styles["BodyText"]),
        Spacer(1, 0.15 * inch),
        Paragraph("Validated result", styles["Heading2"]),
        Paragraph(json.dumps(output, indent=2, default=str).replace("\n", "<br/>"), styles["BodyText"]),
    ]
    doc.build(story)
    return buffer.getvalue()
