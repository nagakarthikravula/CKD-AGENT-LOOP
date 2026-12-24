from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Any, Optional
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.clinical_catalog import CLINICAL_PARAMETERS


PRIMARY_GREEN = colors.HexColor("#0F4D3A")
ACCENT_GREEN = colors.HexColor("#2F7D62")
SAGE_LIGHT = colors.HexColor("#E6F4EC")
ALT_ROW = colors.HexColor("#F8FAFC")
BORDER_GRAY = colors.HexColor("#CBD5E1")
GRID_GRAY = colors.HexColor("#E2E8F0")
CHARCOAL = colors.HexColor("#1E293B")
MUTED_SLATE = colors.HexColor("#475569")
RISK_HIGH_TEXT = colors.HexColor("#B91C1C")
RISK_HIGH_BG = colors.HexColor("#FEF2F2")
RISK_HIGH_BORDER = colors.HexColor("#FECACA")
RISK_MOD_TEXT = colors.HexColor("#B45309")
RISK_MOD_BG = colors.HexColor("#FFFBEB")
RISK_MOD_BORDER = colors.HexColor("#FDE68A")
RISK_LOW_TEXT = colors.HexColor("#0F4D3A")
RISK_LOW_BG = colors.HexColor("#ECFDF5")
RISK_LOW_BORDER = colors.HexColor("#A7F3D0")

IST_TZ = timezone(timedelta(hours=5, minutes=30), name="IST")

# A4 portrait: 595.27 x 841.89 pt. Margins: 38pt L/R -> 519.27pt content width.
PAGE_WIDTH, _ = A4
MARGIN_LR = 38
MARGIN_TOP = 36
MARGIN_BOTTOM = 44
CONTENT_WIDTH = PAGE_WIDTH - (2 * MARGIN_LR)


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


def _safe(value: Any, fallback: str = "Not recorded") -> str:
    if value is None:
        return fallback
    text = str(value).strip()
    return escape(text) if text else fallback


def _build_kidney_logo(width: float = 34, height: float = 28) -> Drawing:
    """Create a vector dual-kidney emblem matching the Jatayuu-CKD brand mark."""
    drawing = Drawing(width, height)

    # Left kidney lobe (Primary Green)
    left_kidney = Path(
        fillColor=PRIMARY_GREEN,
        strokeColor=PRIMARY_GREEN,
        strokeWidth=0.6,
    )
    left_kidney.moveTo(13.5, 24.5)
    left_kidney.curveTo(7.0, 25.5, 2.5, 20.5, 2.5, 14.0)
    left_kidney.curveTo(2.5, 7.5, 7.0, 2.5, 13.0, 3.5)
    left_kidney.curveTo(15.2, 4.0, 15.6, 7.0, 13.8, 9.2)
    left_kidney.curveTo(12.2, 11.2, 12.2, 16.8, 13.8, 18.8)
    left_kidney.curveTo(15.4, 20.8, 15.4, 24.0, 13.5, 24.5)
    left_kidney.closePath()
    drawing.add(left_kidney)

    # Right kidney lobe (Accent Green)
    right_kidney = Path(
        fillColor=ACCENT_GREEN,
        strokeColor=ACCENT_GREEN,
        strokeWidth=0.6,
    )
    right_kidney.moveTo(20.5, 24.5)
    right_kidney.curveTo(27.0, 25.5, 31.5, 20.5, 31.5, 14.0)
    right_kidney.curveTo(31.5, 7.5, 27.0, 2.5, 21.0, 3.5)
    right_kidney.curveTo(18.8, 4.0, 18.4, 7.0, 20.2, 9.2)
    right_kidney.curveTo(21.8, 11.2, 21.8, 16.8, 20.2, 18.8)
    right_kidney.curveTo(18.6, 20.8, 18.6, 24.0, 20.5, 24.5)
    right_kidney.closePath()
    drawing.add(right_kidney)

    # Subtle central ureter stems
    stem = Path(strokeColor=PRIMARY_GREEN, strokeWidth=1.2, fillColor=None)
    stem.moveTo(14.5, 13.0)
    stem.lineTo(16.2, 2.5)
    stem.moveTo(19.5, 13.0)
    stem.lineTo(17.8, 2.5)
    drawing.add(stem)

    return drawing


class _NumberedCanvas(canvas.Canvas):
    def __init__(self, *args, footer_meta: Optional[dict[str, str]] = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self._footer_meta = footer_meta or {}

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_footer(num_pages)
            super().showPage()
        super().save()

    def _draw_footer(self, page_count: int) -> None:
        self.saveState()
        self.setStrokeColor(BORDER_GRAY)
        self.setLineWidth(0.5)
        self.line(MARGIN_LR, 30, PAGE_WIDTH - MARGIN_LR, 30)

        self.setFont("Helvetica", 7.5)
        self.setFillColor(MUTED_SLATE)
        report_id = self._footer_meta.get("report_id", "")
        self.drawString(MARGIN_LR, 18, f"Jatayuu-CKD  ·  Report {report_id}")
        self.drawRightString(
            PAGE_WIDTH - MARGIN_LR,
            18,
            f"Page {self._pageNumber} of {page_count}",
        )
        self.restoreState()


def _risk_palette(risk_category: str) -> tuple[Any, Any, Any]:
    lowered = risk_category.strip().lower()
    if "high" in lowered:
        return RISK_HIGH_TEXT, RISK_HIGH_BG, RISK_HIGH_BORDER
    if "mod" in lowered:
        return RISK_MOD_TEXT, RISK_MOD_BG, RISK_MOD_BORDER
    return RISK_LOW_TEXT, RISK_LOW_BG, RISK_LOW_BORDER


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
    report_version: int = 1,
) -> bytes:
    """Render a clean, A4-formatted PDF report for a saved CKD assessment."""
    del (
        assessment_status,
        input_schema_version,
        submitted_at,
        template_version,
        snapshot_sha256,
    )  # Excluded from user-facing PDF per TUNE-133/TUNE-142
    created_by_name = responsible_staff_name

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN_LR,
        rightMargin=MARGIN_LR,
        topMargin=MARGIN_TOP,
        bottomMargin=MARGIN_BOTTOM,
        title=f"Jatayuu-CKD Assessment Report ({report_id})",
        author="Jatayuu-CKD",
    )

    styles = getSampleStyleSheet()
    brand_title_style = ParagraphStyle(
        "BrandTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=20,
        leading=23,
        textColor=PRIMARY_GREEN,
        spaceBefore=0,
        spaceAfter=1,
    )
    brand_subtitle_style = ParagraphStyle(
        "BrandSubtitle",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10.5,
        leading=13,
        textColor=MUTED_SLATE,
        spaceBefore=0,
        spaceAfter=0,
    )
    header_meta_style = ParagraphStyle(
        "HeaderMeta",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=MUTED_SLATE,
        alignment=TA_RIGHT,
    )
    section_style = ParagraphStyle(
        "SectionTitle",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11.5,
        leading=15,
        textColor=PRIMARY_GREEN,
        spaceBefore=10,
        spaceAfter=5,
        keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "BodyTextCustom",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.2,
        leading=13,
        textColor=CHARCOAL,
    )
    muted_note_style = ParagraphStyle(
        "MutedNote",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.2,
        leading=11.5,
        textColor=MUTED_SLATE,
    )
    table_header_style = ParagraphStyle(
        "TableHeader",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        leading=11,
        textColor=colors.white,
    )
    table_header_right_style = ParagraphStyle(
        "TableHeaderRight",
        parent=table_header_style,
        alignment=TA_RIGHT,
    )
    table_cell_style = ParagraphStyle(
        "TableCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.8,
        leading=11.5,
        textColor=CHARCOAL,
        alignment=TA_LEFT,
    )
    table_cell_right_style = ParagraphStyle(
        "TableCellRight",
        parent=table_cell_style,
        alignment=TA_RIGHT,
        fontName="Helvetica-Bold",
    )

    story: list[Any] = []

    # 1. Branded Header
    logo = _build_kidney_logo(34, 28)
    title_block = [
        Paragraph("Jatayuu-CKD", brand_title_style),
        Paragraph("CKD Assessment Report", brand_subtitle_style),
    ]
    left_brand = Table([[logo, title_block]], colWidths=[40, 260])
    left_brand.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )

    right_meta = Paragraph(
        f"<b>Assessment ID:</b> {_safe(assessment_id)}<br/>"
        f"<b>Report Date:</b> {_safe(_fmt_dt_ist(generated_at))}",
        header_meta_style,
    )

    header_table = Table(
        [[left_brand, right_meta]],
        colWidths=[305, CONTENT_WIDTH - 305],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                ("LINEBELOW", (0, 0), (-1, 0), 1.5, PRIMARY_GREEN),
            ]
        )
    )
    story.append(header_table)
    story.append(Spacer(1, 6))

    # 2. Patient Information
    p_info = snapshot.get("patient", {}) if isinstance(snapshot.get("patient"), dict) else {}
    story.append(Paragraph("Patient Information", section_style))

    patient_rows: list[list[Any]] = [
        [
            Paragraph(f"<b>Patient Code:</b> {_safe(p_info.get('patient_code'))}", body_style),
            Paragraph(f"<b>Patient Name:</b> {_safe(p_info.get('display_name'))}", body_style),
        ],
        [
            Paragraph(
                f"<b>Age:</b> {_safe(p_info.get('age') if p_info.get('age') is not None else p_info.get('synthetic_age_years'))}",
                body_style,
            ),
            Paragraph(
                f"<b>Sex:</b> {_safe(p_info.get('sex') or p_info.get('synthetic_sex'))}",
                body_style,
            ),
        ],
        [
            Paragraph(
                f"<b>Assessment Date:</b> {_safe(_fmt_dt_ist(assessment_cutoff_at))}",
                body_style,
            ),
            Paragraph(
                f"<b>Prepared By:</b> {_safe(created_by_name, 'Clinical Staff')}",
                body_style,
            ),
        ],
    ]
    clinical_notes = snapshot.get("clinical_notes")
    if clinical_notes and str(clinical_notes).strip():
        patient_rows.append(
            [
                Paragraph(f"<b>Clinical Notes:</b> {_safe(clinical_notes)}", body_style),
                "",
            ]
        )

    patient_table = Table(patient_rows, colWidths=[CONTENT_WIDTH / 2, CONTENT_WIDTH / 2])
    patient_table_style = [
        ("BACKGROUND", (0, 0), (-1, -1), ALT_ROW),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, GRID_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]
    if len(patient_rows) == 4:
        patient_table_style.append(("SPAN", (0, 3), (1, 3)))
    patient_table.setStyle(TableStyle(patient_table_style))
    story.append(patient_table)

    # 3. Prediction Summary
    if research_prediction:
        story.append(Paragraph("Prediction Summary", section_style))
        score_val = float(research_prediction.get("prediction_score_percent", 0.0))
        risk_cat = str(research_prediction.get("risk_category") or "Unknown")
        risk_text_color, risk_bg_color, risk_border_color = _risk_palette(risk_cat)
        horizon_months = _safe(research_prediction.get("prediction_horizon_months"), "12")

        score_label_style = ParagraphStyle(
            "ScoreLabel",
            parent=muted_note_style,
            fontSize=8.5,
            leading=11,
            spaceAfter=2,
        )
        score_big_style = ParagraphStyle(
            "ScoreBig",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=28,
            leading=32,
            textColor=risk_text_color,
            spaceBefore=2,
            spaceAfter=4,
        )
        risk_badge_style = ParagraphStyle(
            "RiskBadge",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=15,
            textColor=risk_text_color,
        )

        left_score_cell = [
            Paragraph("Estimated CKD Progression Risk", score_label_style),
            Paragraph(f"{score_val:.2f}%", score_big_style),
            Paragraph(_safe(risk_cat), risk_badge_style),
        ]
        right_details_cell = Paragraph(
            f"<b>Prediction Horizon:</b> {horizon_months} months<br/>"
            "<b>Prediction Target:</b> Estimated probability of a 5% eGFR decline over the next 12 months.<br/>"
            f"<b>Result Date:</b> {_safe(_fmt_iso_ist(research_prediction.get('executed_at')))}<br/>"
            "<b>Result Status:</b> Saved",
            body_style,
        )

        pred_table = Table(
            [[left_score_cell, right_details_cell]],
            colWidths=[175, CONTENT_WIDTH - 175],
        )
        pred_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), risk_bg_color),
                    ("BOX", (0, 0), (-1, -1), 0.9, risk_border_color),
                    ("LINEAFTER", (0, 0), (0, -1), 0.6, risk_border_color),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 10),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                    ("LEFTPADDING", (0, 0), (-1, -1), 12),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ]
            )
        )
        story.append(pred_table)
        story.append(Spacer(1, 5))
        story.append(
            Paragraph(
                "Research estimate using synthetic data. Not clinically validated or intended for medical decisions.",
                muted_note_style,
            )
        )
    else:
        story.append(Paragraph("Prediction Availability", section_style))
        no_pred_table = Table(
            [
                [
                    Paragraph(
                        "Prediction not executed. No prediction result has been generated for this assessment.",
                        body_style,
                    )
                ]
            ],
            colWidths=[CONTENT_WIDTH],
        )
        no_pred_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), ALT_ROW),
                    ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
                    ("TOPPADDING", (0, 0), (-1, -1), 9),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ]
            )
        )
        story.append(no_pred_table)
        story.append(Spacer(1, 5))
        story.append(
            Paragraph(
                "This report contains synthetic research records and is not clinically validated or intended for medical decisions.",
                muted_note_style,
            )
        )

    # 4. Recorded Clinical Measurements
    story.append(Paragraph("Recorded Clinical Measurements", section_style))
    obs_list = snapshot.get("observations", []) if isinstance(snapshot.get("observations"), list) else []
    latest_by_type: dict[str, dict[str, Any]] = {}
    for item in obs_list:
        if not isinstance(item, dict):
            continue
        obs_type = str(item.get("observation_type") or "")
        if obs_type and obs_type not in latest_by_type:
            latest_by_type[obs_type] = item

    measurement_rows: list[list[Any]] = [
        [
            Paragraph("Clinical Parameter", table_header_style),
            Paragraph("Recorded Value", table_header_right_style),
            Paragraph("Unit", table_header_style),
            Paragraph("Observed At (IST)", table_header_style),
            Paragraph("Status", table_header_style),
        ]
    ]
    for param in CLINICAL_PARAMETERS.values():
        obs = latest_by_type.get(param.observation_type)
        if obs is not None:
            raw_val = (
                obs.get("value_numeric")
                if obs.get("value_numeric") is not None
                else obs.get("numeric_value")
            )
            if isinstance(raw_val, (int, float)):
                val_text = f"{float(raw_val):.2f}"
                orig_val = obs.get("original_value")
                orig_unit = obs.get("original_unit")
                if orig_val is not None and orig_unit and orig_unit != obs.get("unit"):
                    val_text = f"{val_text} (entered: {escape(str(orig_val))} {escape(str(orig_unit))})"
                else:
                    val_text = val_text.rstrip("0").rstrip(".")
            else:
                val_text = _safe(raw_val)
            unit_text = _safe(obs.get("unit"), param.canonical_unit)
            obs_at = _fmt_iso_ist(obs.get("observed_at"))
            status_text = "Recorded"
        else:
            val_text = "Not recorded"
            unit_text = param.canonical_unit
            obs_at = "Not recorded"
            status_text = "Not recorded"

        measurement_rows.append(
            [
                Paragraph(_safe(param.label), table_cell_style),
                Paragraph(val_text, table_cell_right_style if obs is not None else table_cell_style),
                Paragraph(_safe(unit_text), table_cell_style),
                Paragraph(_safe(obs_at), table_cell_style),
                Paragraph(status_text, table_cell_style),
            ]
        )

    meas_table = Table(
        measurement_rows,
        colWidths=[158, 90, 82, 116, CONTENT_WIDTH - 446],
        repeatRows=1,
    )
    meas_style = [
        ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_GREEN),
        ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
        ("LINEBELOW", (0, 1), (-1, -1), 0.35, GRID_GRAY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, 0), 6.5),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 6.5),
        ("TOPPADDING", (0, 1), (-1, -1), 5.0),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 5.0),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]
    for idx in range(1, len(measurement_rows)):
        bg = colors.white if idx % 2 == 1 else ALT_ROW
        meas_style.append(("BACKGROUND", (0, idx), (-1, idx), bg))
    meas_table.setStyle(TableStyle(meas_style))
    story.append(meas_table)

    # 5. Report Reference Information
    story.append(Paragraph("Report Reference Information", section_style))
    ref_table = Table(
        [
            [
                Paragraph(f"<b>Report ID:</b> {_safe(report_id)}", body_style),
                Paragraph(f"<b>Report Version:</b> v{report_version}", body_style),
            ],
            [
                Paragraph(f"<b>Assessment ID:</b> {_safe(assessment_id)}", body_style),
                Paragraph(f"<b>Generated At:</b> {_safe(_fmt_dt_ist(generated_at))}", body_style),
            ],
        ],
        colWidths=[CONTENT_WIDTH / 2, CONTENT_WIDTH / 2],
    )
    ref_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), ALT_ROW),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER_GRAY),
                ("INNERGRID", (0, 0), (-1, -1), 0.35, GRID_GRAY),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    story.append(ref_table)

    footer_meta = {
        "report_id": report_id,
        "assessment_id": assessment_id,
    }
    doc.build(
        story,
        canvasmaker=lambda *args, **kwargs: _NumberedCanvas(
            *args, footer_meta=footer_meta, **kwargs
        ),
    )
    return buffer.getvalue()
