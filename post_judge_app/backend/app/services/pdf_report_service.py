from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Any, Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.clinical_catalog import CLINICAL_PARAMETERS


PRIMARY_GREEN = colors.HexColor("#0F4D3A")
ACCENT_GREEN = colors.HexColor("#2F7D62")
SAGE_LIGHT = colors.HexColor("#E6F4EC")
ALT_ROW = colors.HexColor("#F8FAFC")
BORDER_GRAY = colors.HexColor("#CBD5E1")
CHARCOAL = colors.HexColor("#1E293B")
MUTED_SLATE = colors.HexColor("#475569")
WARN_BG = colors.HexColor("#FEF3C7")
WARN_TEXT = colors.HexColor("#92400E")
IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")


def _fmt_dt_ist(dt: Optional[datetime]) -> str:
    if dt is None:
        return "Not recorded"
    utc_dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    ist_dt = utc_dt.astimezone(IST_TZ)
    return f"{ist_dt.strftime('%d %b %Y, %H:%M')} IST"


def _fmt_iso_ist(raw: Any) -> str:
    if not raw:
        return "Not recorded"
    try:
        parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return _fmt_dt_ist(parsed)
    except ValueError:
        return str(raw)


def _readable_status(status: str) -> str:
    return {
        "SUBMITTED_AWAITING_MODEL": "Awaiting model",
        "DRAFT": "Draft",
        "VALIDATED": "Validated",
        "CANCELLED": "Cancelled",
        "NOT_EXECUTED": "Not executed",
    }.get(status, status)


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
        self.setFillColor(MUTED_SLATE)
        left_text = (
            f"Report: {self._footer_meta['report_id'][:8]}  |  "
            f"Assessment: {self._footer_meta['assessment_id'][:8]}  |  "
            f"Template: {self._footer_meta['template_version']}"
        )
        right_text = f"Page {self._pageNumber} of {page_count}"
        self.drawString(18 * mm, 10.5 * mm, left_text)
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
    research_prediction: Optional[dict[str, Any]] = None,
) -> bytes:
    """Render a calm, medical-document synthetic assessment report using ReportLab."""
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=23 * mm,
        title=f"Jatayuu - CKD Clinical Assessment Report ({report_id})",
        author="Jatayuu - CKD Research Prototype",
    )

    styles = getSampleStyleSheet()
    brand_style = ParagraphStyle(
        "JatayuuBrand",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        textColor=PRIMARY_GREEN,
        spaceAfter=1,
    )
    heading_style = ParagraphStyle(
        "JatayuuHeading",
        parent=styles["Heading2"],
        fontName="Helvetica",
        fontSize=11,
        leading=14,
        textColor=ACCENT_GREEN,
        spaceAfter=8,
    )
    section_style = ParagraphStyle(
        "JatayuuSection",
        parent=styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=10.5,
        leading=14,
        textColor=PRIMARY_GREEN,
        spaceBefore=11,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "JatayuuBody",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13,
        textColor=CHARCOAL,
    )
    disclaimer_style = ParagraphStyle(
        "JatayuuDisclaimer",
        parent=body_style,
        fontSize=8.5,
        leading=12,
        textColor=WARN_TEXT,
    )

    story: list[Any] = []

    # 1 & 2. Branding & Heading
    story.append(Paragraph("Jatayuu - CKD", brand_style))
    story.append(Paragraph("Clinical Assessment Report (Synthetic Assessment Summary Report)", heading_style))

    # 10. Top Synthetic-Data Disclaimer
    disclaimer_table = Table(
        [
            [
                Paragraph(
                    "<b>SYNTHETIC DEVELOPMENT DATA — NOT FOR CLINICAL USE</b><br/>"
                    "This document records stored synthetic assessment inputs only. "
                    "It is not a clinical diagnosis, CKD risk prediction, or treatment recommendation.",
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
                ("BOX", (0, 0), (-1, -1), 0.6, WARN_TEXT),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(disclaimer_table)
    story.append(Spacer(1, 6))

    # 3. Patient Identification & Demographics
    p_info = snapshot.get("patient", {}) if isinstance(snapshot.get("patient"), dict) else {}
    story.append(Paragraph("Patient Identification &amp; Demographics", section_style))
    patient_table = Table(
        [
            [
                Paragraph(f"<b>Patient Code:</b> {_safe(p_info.get('patient_code'))}", body_style),
                Paragraph(f"<b>Patient Reference:</b> {_safe(p_info.get('id'))}", body_style),
            ],
            [
                Paragraph(f"<b>Age (Years):</b> {_safe(p_info.get('synthetic_age_years'))}", body_style),
                Paragraph(f"<b>Sex:</b> {_safe(p_info.get('synthetic_sex'))}", body_style),
            ],
            [
                Paragraph(f"<b>Synthetic Record:</b> {_safe('Yes' if p_info.get('is_synthetic', True) else 'No')}", body_style),
                Paragraph(f"<b>Submitted At:</b> {_safe(_fmt_dt_ist(submitted_at))}", body_style),
            ],
        ],
        colWidths=[87 * mm, 87 * mm],
    )
    patient_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                ("BOX", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER_GRAY),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(patient_table)

    # 4. Assessment & Report Metadata
    story.append(Paragraph("Assessment &amp; Report Metadata", section_style))
    meta_table = Table(
        [
            [
                Paragraph(f"<b>Report ID:</b> {_safe(report_id)}", body_style),
                Paragraph(f"<b>Generated At:</b> {_safe(_fmt_dt_ist(generated_at))}", body_style),
            ],
            [
                Paragraph(f"<b>Assessment ID:</b> {_safe(assessment_id)}", body_style),
                Paragraph(f"<b>Assessment Cutoff:</b> {_safe(_fmt_dt_ist(assessment_cutoff_at))}", body_style),
            ],
            [
                Paragraph(f"<b>Workflow Status:</b> {_safe(_readable_status(assessment_status))}", body_style),
                Paragraph(f"<b>Responsible Staff:</b> {_safe(responsible_staff_name)}", body_style),
            ],
        ],
        colWidths=[87 * mm, 87 * mm],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), SAGE_LIGHT),
                ("BOX", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER_GRAY),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("PADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(meta_table)

    # 5. Clinical Observations
    story.append(Paragraph("Clinical Observations", section_style))
    obs_rows: list[list[Any]] = [
        [
            Paragraph("<b>Parameter</b>", body_style),
            Paragraph("<b>Observed At</b>", body_style),
            Paragraph("<b>Recorded Value</b>", body_style),
            Paragraph("<b>Canonical Unit</b>", body_style),
        ]
    ]
    raw_obs = snapshot.get("observations", [])
    if isinstance(raw_obs, list) and raw_obs:
        for item in raw_obs:
            if not isinstance(item, dict):
                continue
            obs_key = str(item.get("observation_type") or "")
            spec = CLINICAL_PARAMETERS.get(obs_key)
            label = spec.label if spec else obs_key
            if item.get("is_missing") or item.get("numeric_value") is None:
                val_text = "Not recorded"
            else:
                prec = spec.display_precision if spec else 2
                canon_str = f"{float(item['numeric_value']):.{prec}f}"
                orig_val = item.get("original_value")
                orig_unit = item.get("original_unit")
                if orig_val is not None and orig_unit and orig_unit != item.get("unit"):
                    val_text = f"{canon_str} (entered: {orig_val} {orig_unit})"
                else:
                    val_text = canon_str
            obs_rows.append(
                [
                    Paragraph(_safe(label), body_style),
                    Paragraph(_safe(_fmt_iso_ist(item.get("observed_at"))), body_style),
                    Paragraph(_safe(val_text), body_style),
                    Paragraph(_safe(item.get("unit")), body_style),
                ]
            )
    else:
        obs_rows.append(
            [
                Paragraph("No observations recorded", body_style),
                Paragraph("Not recorded", body_style),
                Paragraph("Not recorded", body_style),
                Paragraph("Not recorded", body_style),
            ]
        )

    obs_style_cmds: list[Any] = [
        ("BACKGROUND", (0, 0), (-1, 0), SAGE_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]
    for r_idx in range(1, len(obs_rows)):
        if r_idx % 2 == 0:
            obs_style_cmds.append(("BACKGROUND", (0, r_idx), (-1, r_idx), ALT_ROW))

    obs_table = Table(
        obs_rows,
        colWidths=[52 * mm, 48 * mm, 44 * mm, 30 * mm],
        repeatRows=1,
    )
    obs_table.setStyle(TableStyle(obs_style_cmds))
    story.append(obs_table)

    # 6. Assessment Summary
    story.append(Paragraph("Assessment Summary", section_style))
    story.append(
        Paragraph(
            f"<b>Clinical Notes:</b> {_safe(snapshot.get('clinical_notes'))}<br/>"
            f"<b>Input Schema Version:</b> {_safe(input_schema_version)}  |  "
            f"<b>Created:</b> {_safe(_fmt_dt_ist(created_at))}",
            body_style,
        )
    )

    # 7. Prediction Availability
    story.append(Paragraph("Prediction Availability", section_style))
    story.append(
        Paragraph(
            "Prediction not executed. No approved model is currently available.",
            body_style,
        )
    )

    # 8. Explanation Availability
    story.append(Paragraph("Explanation Availability", section_style))
    story.append(
        Paragraph(
            "Model explanation unavailable because no authorized prediction has been executed.",
            body_style,
        )
    )

    if research_prediction:
        story.append(
            Paragraph(
                "Synthetic Research Model Output (Not Judge-Approved / Not Clinically Validated)",
                section_style,
            )
        )
        rp_table = Table(
            [
                [
                    Paragraph(
                        f"<b>Model Family:</b> {_safe(research_prediction.get('model_family'))}",
                        body_style,
                    ),
                    Paragraph(
                        f"<b>Classification:</b> {_safe(research_prediction.get('classification'))}",
                        body_style,
                    ),
                ],
                [
                    Paragraph(
                        f"<b>Research Target:</b> {_safe(research_prediction.get('prediction_target'))} "
                        f"({_safe(research_prediction.get('prediction_horizon_months'))}-month horizon)",
                        body_style,
                    ),
                    Paragraph(
                        f"<b>Executed At:</b> {_safe(_fmt_iso_ist(research_prediction.get('executed_at')))}",
                        body_style,
                    ),
                ],
                [
                    Paragraph(
                        f"<b>Gradient Boosting Output:</b> "
                        f"{float(research_prediction.get('gradient_boosting_probability', 0.0)) * 100:.2f}% "
                        f"(class {int(research_prediction.get('gradient_boosting_class', 0))})",
                        body_style,
                    ),
                    Paragraph(
                        f"<b>Logistic Regression Output:</b> "
                        f"{float(research_prediction.get('logistic_regression_probability', 0.0)) * 100:.2f}% "
                        f"(class {int(research_prediction.get('logistic_regression_class', 0))})",
                        body_style,
                    ),
                ],
                [
                    Paragraph(
                        f"<b>Bundle Identity:</b> {_safe(research_prediction.get('model_bundle_identity'))}",
                        body_style,
                    ),
                    Paragraph(
                        f"<b>Bundle SHA-256:</b> {_safe(str(research_prediction.get('model_bundle_sha256', ''))[:24])}...",
                        body_style,
                    ),
                ],
            ],
            colWidths=[87 * mm, 87 * mm],
        )
        rp_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), ALT_ROW),
                    ("BOX", (0, 0), (-1, -1), 0.5, BORDER_GRAY),
                    ("INNERGRID", (0, 0), (-1, -1), 0.35, BORDER_GRAY),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(rp_table)
        story.append(Spacer(1, 4))
        story.append(
            Paragraph(
                f"<b>Research Limitations:</b> {_safe(research_prediction.get('limitations'))}",
                disclaimer_style,
            )
        )

    # 9. Report Information
    story.append(Paragraph("Report Information", section_style))
    story.append(
        Paragraph(
            f"<b>Template Version:</b> {_safe(template_version)}  |  "
            f"<b>Snapshot SHA-256:</b> {_safe(snapshot_sha256[:24] + '...')}",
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
