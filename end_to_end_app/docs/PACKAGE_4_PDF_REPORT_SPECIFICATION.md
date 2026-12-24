# Package 4 — PDF Report Specification

- **Library:** `reportlab==4.5.1` (verified with `pypdf==6.21.4`, `pillow==13.0.0`)
- **Template Version:** `p4-v1`
- **Page Size & Margins:** A4, 18 mm left/right/top margins, **23 mm** bottom margin
- **Per-Page Footer (`_NumberedCanvas._draw_footer`):**
  - Divider rule at `20 mm`
  - Prominent synthetic-data warning on **every page** at `16 mm`: `SYNTHETIC DATA — NOT FOR CLINICAL USE`
  - Metadata & pagination at `10.5 mm`: `Report: <id> | Assessment: <id> | Template: p4-v1` and `Page X of Y`
- **Sections:** Header + Amber Prototype Banner, Patient Information (Captured Snapshot), Clinical Observation Summary (`repeatRows=1`, missing values rendered as `Not recorded`), Assessment Information, Prediction Status (`Prediction not executed. No approved model is currently available.`), Explanation Status (`Model explanation unavailable because no authorized prediction has been executed.`).
- **Storage & Integrity:** Atomic temp-file write + `os.replace` under `REPORT_STORAGE_DIR` (outside `public/`), 5 MiB size limit (`413`), SHA-256 verification on preview/download (`409` on mismatch, `404` on missing), orphan-file cleanup on DB failure.
