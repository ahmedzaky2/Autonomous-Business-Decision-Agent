from __future__ import annotations

from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.schemas import DecisionReport


def export_report_pdf(report: DecisionReport) -> bytes:
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, title="Vendor Decision Report")
    styles = getSampleStyleSheet()
    story = [
        Paragraph("Vendor Evaluation Decision Report", styles["Title"]),
        Paragraph(report.disclaimer, styles["Italic"]),
        Spacer(1, 0.2 * inch),
        Paragraph("Executive Summary", styles["Heading2"]),
        Paragraph(report.executive_summary, styles["BodyText"]),
        Spacer(1, 0.15 * inch),
        Paragraph(
            f"Recommended vendor: {report.recommended_vendor_name or 'None'}",
            styles["Heading3"],
        ),
        Paragraph(
            f"Alternative vendor: {report.alternative_vendor_name or 'None'}",
            styles["BodyText"],
        ),
        Spacer(1, 0.15 * inch),
        Paragraph("Vendor Ranking", styles["Heading2"]),
    ]

    table_data = [["Rank", "Vendor", "Overall", "Technical", "Financial", "SLA", "Mandatory"]]
    for row in report.ranking:
        table_data.append(
            [
                str(row.get("rank")),
                str(row.get("vendor")),
                str(row.get("overall_score")),
                str(row.get("technical_score")),
                str(row.get("financial_score")),
                str(row.get("sla_score")),
                str(row.get("mandatory_compliance")),
            ]
        )
    table = Table(table_data, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f2744")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#f4f7fb")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(table)
    story.append(Spacer(1, 0.2 * inch))

    sections = [
        ("Recommendation rationale", report.recommendation_rationale),
        ("Why alternatives were not selected", report.why_alternatives_not_selected),
        ("Trade-offs", report.trade_offs),
        ("Missing information", report.missing_information),
        ("Confidence limitations", report.confidence_limitations),
        ("Conditions before approval", report.conditions_before_approval),
    ]
    for title, items in sections:
        story.append(Paragraph(title, styles["Heading2"]))
        if not items:
            story.append(Paragraph("None recorded.", styles["BodyText"]))
        for item in items:
            story.append(Paragraph(f"• {item}", styles["BodyText"]))
        story.append(Spacer(1, 0.1 * inch))

    story.append(Paragraph("Risk Assessment", styles["Heading2"]))
    for risk in report.risk_assessment:
        story.append(
            Paragraph(
                f"• [{risk.severity.upper()}] {risk.vendor_id}: {risk.description}",
                styles["BodyText"],
            )
        )

    doc.build(story)
    return buffer.getvalue()
