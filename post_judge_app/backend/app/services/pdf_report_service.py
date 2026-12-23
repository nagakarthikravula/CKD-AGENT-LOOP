from datetime import datetime
from io import BytesIO
from typing import Any, Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


PRIMARY_GREEN = colors.HexColor("#0F4D3A")
ACCENT_GREEN = colors.HexColor("#2F7D62")
SAGE_LIGHT = colors.HexColor("#E6F4EC")
BORDER_GRAY = colors.HexColor("#CBD5E1")
WARN_BG = colors.HexColor("#FEF3C7")
WARN_TEXT = colors.HexColor("#92400E")


class _NumberedCanvas(canvas.Canvas):
    def __init__(self, *args: Any, footer_meta: dict[str, str], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self._footer_meta = footer_meta

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(num_pages)
            super().showPage()
        super().save()

    def _draw_footer(self, page_count: int) -> None:
        self.saveState()
        self.setStrokeColor(BORDER_GRAY)
        self.setLineWidth(0.4)
        self.line(18 * mm, 20 * mm, A4[0] - 18 * mm, 20 * mm)

        self.setFont("Helvetica-Bold", 7.5)
        self.setFillColor(WARN_TEXT)
        self.drawString(18 * mm, 16 * mm, "SYNTHETIC DATA — NOT FOR CLINICAL USE")

        self.setFont("Helvetica", 8)
        self.setFillColor(colors.HexColor("#475569"))
        left_text = (
            f"Report: {self._footer_meta['report_id']}  |  "
            f"Assessment: {self._footer_meta['assessment_id']}  |  "
            f"Template: {self._footer_meta['template_version']}"
        )
        right_text = f"Page {self._pageNumber} of {page_count}"
        self.drawString(18 * mm, 10.5 * mm, left_text[:105])
        self.drawRightString(A4[0] - 18 * mm, 10.5 * mm, right_text)
        self.restoreState()


def _safe(value: Any) -> str:
    if value is None:
        return "Not recorded"
    return escape(str(value))


def build_assessment_pdf(
    *,
    report_id: str,
    generated_at: datetime,
    template_version: str,
    assessment_id: str,
    assessment_status: str,
    input_schema_version: str,
    assessment_cutoff_at: datetime,
    created_at: datetime,
    submitted_at: Optional[datetime],
    responsible_staff_name: Optional[str],
    snapshot: dict[str, Any],
    snapshot_sha256: str,
) -> bytes:
    """Render a synthetic assessment summary PDF using ReportLab without executing any model."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=23 * mm,
        title=f"Jatayuu - CKD Synthetic Assessment Summary Report ({report_id})",
        author="Jatayuu - CKD Research Prototype",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "JatayuuTitle",
        parent=styles["Heading1"],
        fontSize=16,
        leading=20,
        textColor=PRIMARY_GREEN,
        spaceAfter=2,
    )
    subtitle_style = ParagraphStyle(
        "JatayuuSubtitle",
        parent=styles["Heading2"],
        fontSize=11,
        leading=14,
        textColor=ACCENT_GREEN,
        spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "JatayuuSection",
        parent=styles["Heading3"],
        fontSize=10.5,
        leading=14,
        textColor=PRIMARY_GREEN,
        spaceBefore=10,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "JatayuuBody",
        parent=styles["Normal"],
        fontSize=9,
        leading=12.5,
        textColor=colors.HexColor("#1E293B"),
    )
    disclaimer_style = ParagraphStyle(
        "JatayuuDisclaimer",
        parent=body_style,
        fontSize=8.5,
        leading=12,
        textColor=WARN_TEXT,
    )

    story: list[Any] = []

    # A. Header
    story.append(Paragraph("Jatayuu - CKD", title_style))
    story.append(Paragraph("Synthetic Assessment Summary Report", subtitle_style))

    header_table = Table(
        [
            [
                Paragraph(f"<b>Report ID:</b> {_safe(report_id)}", body_style),
                Paragraph(f"<b>Template Version:</b> {_safe(template_version)}", body_style),
            ],
            [
                Paragraph(f"<b>Generated At (UTC):</b> {_safe(generated_at.isoformat())}", body_style),
                Paragraph(f"<b>Assessment ID:</b> {_safe(assessment_id)}", body_style),
            ],
        ],
        colWidths=[87 * mm, 87 * mm],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SAGE_LIGHT),
                ("BOX", (0, 0), (-1, -1), 0.75, ACCENT_GREEN),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER_GRAY),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(header_table)
    story.append(Spacer(1, 6))

    # G. Prominent Development Limitation banner near top
    disclaimer_table = Table(
        [
            [
                Paragraph(
                    "<b>SYNTHETIC DEVELOPMENT DATA — NOT FOR CLINICAL USE</b><br/>"
                    "This document is a record of stored assessment information. "
                    "It is not a medical diagnosis, clinical risk prediction or treatment recommendation.",
                    disclaimer_style,
                )
            ]
        ],
        colWidths=[174 * mm],
    )
    disclaimer_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), WARN_BG),
                ("BOX", (0, 0), (-1, -1), 0.75, WARN_TEXT),
                ("PADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(disclaimer_table)

    # B. Patient Information (from immutable snapshot)
    p_info = snapshot.get("patient", {}) if isinstance(snapshot.get("patient"), dict) else {}
    story.append(Paragraph("Patient Information (Captured Snapshot)", section_style))
    patient_table = Table(
        [
            [
                Paragraph(f"<b>Synthetic Patient Code:</b> {_safe(p_info.get('patient_code'))}", body_style),
                Paragraph(f"<b>Synthetic Patient ID:</b> {_safe(p_info.get('id'))}", body_style),
            ],
            [
                Paragraph(f"<b>Synthetic Age (Years):</b> {_safe(p_info.get('synthetic_age_years'))}", body_style),
                Paragraph(f"<b>Synthetic Sex:</b> {_safe(p_info.get('synthetic_sex'))}", body_style),
            ],
            [
                Paragraph(f"<b>Submitted At (UTC):</b> {_safe(submitted_at.isoformat() if submitted_at else None)}", body_style),
                Paragraph(f"<b>Synthetic Only:</b> {_safe('Yes' if p_info.get('is_synthetic', True) else 'No')}", body_style),
            ],
        ],
        colWidths=[87 * mm, 87 * mm],
    )
    patient_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER_GRAY),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(patient_table)

    # C. Clinical Observation Summary
    story.append(Paragraph("Clinical Observation Summary", section_style))
    obs_rows: list[list[Any]] = [
        [
            Paragraph("<b>Parameter</b>", body_style),
            Paragraph("<b>Observed At</b>", body_style),
            Paragraph("<b>Value</b>", body_style),
            Paragraph("<b>Unit</b>", body_style),
        ]
    ]
    raw_obs = snapshot.get("observations", [])
    if isinstance(raw_obs, list) and raw_obs:
        for item in raw_obs:
            if not isinstance(item, dict):
                continue
            val_text = (
                "Not recorded"
                if item.get("is_missing") or item.get("numeric_value") is None
                else str(item.get("numeric_value"))
            )
            obs_rows.append(
                [
                    Paragraph(_safe(item.get("observation_type")), body_style),
                    Paragraph(_safe(item.get("observed_at")), body_style),
                    Paragraph(_safe(val_text), body_style),
                    Paragraph(_safe(item.get("unit")), body_style),
                ]
            )
    else:
        obs_rows.append(
            [
                Paragraph("Not recorded", body_style),
                Paragraph("Not recorded", body_style),
                Paragraph("Not recorded", body_style),
                Paragraph("Not recorded", body_style),
            ]
        )

    obs_table = Table(
        obs_rows,
        colWidths=[46 * mm, 58 * mm, 36 * mm, 34 * mm],
        repeatRows=1,
    )
    obs_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), SAGE_LIGHT),
                ("BOX", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER_GRAY),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(obs_table)

    # D. Assessment Information
    story.append(Paragraph("Assessment Information", section_style))
    assess_table = Table(
        [
            [
                Paragraph(f"<b>Workflow Status:</b> {_safe(assessment_status)}", body_style),
                Paragraph(f"<b>Responsible Staff:</b> {_safe(responsible_staff_name)}", body_style),
            ],
            [
                Paragraph(f"<b>Created At (UTC):</b> {_safe(created_at.isoformat())}", body_style),
                Paragraph(f"<b>Assessment Cutoff (UTC):</b> {_safe(assessment_cutoff_at.isoformat())}", body_style),
            ],
            [
                Paragraph(f"<b>Input Schema Version:</b> {_safe(input_schema_version)}", body_style),
                Paragraph(f"<b>Snapshot SHA-256:</b> {_safe(snapshot_sha256[:24] + '...')}", body_style),
            ],
            [
                Paragraph(f"<b>Clinical Notes:</b> {_safe(snapshot.get('clinical_notes'))}", body_style),
                Paragraph("<b>Authoritative ML Contract:</b> Not yet integrated", body_style),
            ],
        ],
        colWidths=[87 * mm, 87 * mm],
    )
    assess_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, BORDER_GRAY),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(assess_table)

    # E. Prediction Status
    story.append(Paragraph("Prediction Status", section_style))
    story.append(
        Paragraph(
            "Prediction not executed. No approved model is currently available.",
            body_style,
        )
    )

    # F. Explanation Status
    story.append(Paragraph("Explanation Status", section_style))
    story.append(
        Paragraph(
            "Model explanation unavailable because no authorized prediction has been executed.",
            body_style,
        )
    )

    footer_meta = {
        "report_id": report_id,
        "assessment_id": assessment_id,
        "template_version": template_version,
    }
    doc.build(
        story,
        canvasmaker=lambda *args, **kwargs: _NumberedCanvas(
            *args, footer_meta=footer_meta, **kwargs
        ),
    )
    return buffer.getvalue()
