# CKD Agent Loop — Member 1 Evaluation Deliverables (`evaluation/`)

This directory consolidates **independently authored, sanitized, publication-eligible Member 1 deliverables** for the CKD Agent Loop research proof of concept.

> **Important Publication Boundary:** Recipient-restricted Member 2 (`M2_Agent_Demo.zip`) and Member 3 (`M3_Judge_Demo.zip`) packages, extracted third-party evidence payloads, fitted `.joblib` artifacts, raw datasets, raw MLflow tracking databases, genuine attempt ledgers, and internal workstation paths are **intentionally excluded** from this repository.

## Directory Map

| Path | Contents |
|---|---|
| `ml_demo/` | Portable read-only Member 1 ML evaluation demo (`ML_Evaluation_Demo.py`) and concise summaries |
| `unified_demo/` | Portable localhost-only unified dashboard (`launcher.py`, `dashboard/`, `config/components.example.json`, `START_DEMO.*`) with graceful missing-component handling |
| `documentation/architecture/` | Final Member 1 system architecture |
| `documentation/performance/` | Historical pooled out-of-fold & landmark metrics summary |
| `documentation/installation/` | Installation and safe non-fitting execution guide |
| `documentation/integration/` | Inactive implementation plan, dependency register, GitHub summary, preparation report |
| `documentation/presentation/` | Demonstration script and presentation slide outline |
| `verification/` | `PUBLICATION_VERIFICATION_REPORT.md` and `DEMONSTRATION_STATUS.md` |

## Quick Launch (Portable Source Checkout)

```bash
# 1. Read-only ML summary demo (works from any fresh clone; zero training/dataset access)
python -B evaluation/ml_demo/ML_Evaluation_Demo.py

# 2. Unified presentation dashboard (localhost-only; shows COMPONENT_PACKAGE_REQUIRED for excluded external packages)
python -B evaluation/unified_demo/launcher.py
```

## Fresh-Clone Note
A fresh GitHub clone contains all independently authored ML pipeline source, documentation, tests, portable demo scripts, and historical summary tables. Locally retained runtime resources (datasets, `18` `.joblib` artifacts, `mlruns/`, `106/106 CLOSED` ledger) and separately authorized Agent/Judge packages must be supplied independently outside Git if full internal execution is required.

## Governance Status
- Gate A: `CLOSED` (specification scope) | Gate B, `DEC-14`, `DEC-15`: `OPEN`
- Shared V5: `NOT_COLLECTIVELY_APPROVED` | Controlled R2 release: `WITHHELD` | `M1-A28`: `INACTIVE`
- Additional authorized predictive attempts: `0` | Not clinically validated | Not production-ready
