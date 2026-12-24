# APP-PRE6-002 Deferred Decision Register

## 1. Upstream Decisions Required Before Package 6

| ID | Topic | Owner | Current Status |
|---|---|---|---|
| `DEC-14` | Artifact reference format, URI scheme, and ownership | Member 1 / 2 / 3 | `OPEN` |
| `DEC-15` | MLflow lineage contract and tracking URI ownership | Member 1 / 2 / 3 | `OPEN` |
| `Shared V5` | Reconcile `shared/constants.py` (`1.0.0`) vs `ml/contracts_proposal.py` (`2.0.0`) | Member 1 / 2 / 3 | `OPEN` |
| `PRE6-D01` | Exact longitudinal formulas (`visit_count`, `history_duration_months`, `months_since_last_visit`, `egfr_std` ddof, `egfr_change_*`, `*_slope_per_year`, `kidney_marker_abnormal`, `glucose_mg_dl` context) | Member 1 | `PENDING` |
| `PRE6-D02` | Handling of `UNKNOWN` medical history & `OTHER`/`UNKNOWN` sex at prediction eligibility gate | Member 1 / 3 | `PENDING` |
| `PRE6-D03` | Minimum-history / missing-history eligibility rules | Member 1 / 3 | `PENDING` |
| `PRE6-D04` | Encounter schema necessity (`clinical_encounters` table) if same-day multiple visits must be distinguished | Member 1 / App | `DEFERRED` |
| `PRE6-D05` | Catalog additions (`urine_albumin_ug_ml`, `urine_creatinine_mg_dl`, optional `hemoglobin`) | Member 1 / App | `DEFERRED` |
| `PRE6-D06` | Local explanation artifact / SHAP contract (`shap` not in `requirements.in`) | Member 1 / 3 | `PENDING` |

## 2. Preserved Deferred Application UI Backlog (`FINAL-01` – `FINAL-08`)

- `FINAL-01`: Reconcile mandatory clinical parameters after authoritative model contract release.
- `FINAL-02`: Measurement-limit validation defect fixed in `PRE6-02.08`; broader UI redesign deferred.
- `FINAL-03`: Enlarge Record Clinical Observations modal and remove `Bulk Entry` terminology.
- `FINAL-04`: Defer permanent patient deletion beyond POC scope.
- `FINAL-05`: Replace `Demographics` terminology with `Patient Details` / `Patient Information`.
- `FINAL-06`: Further Staff About page layout expansion/centering if needed.
- `FINAL-07`: Remaining staff-facing alert/notification polish.
- `FINAL-08`: Role-specific staff/admin footer redesign preserving synthetic-use disclosure.
