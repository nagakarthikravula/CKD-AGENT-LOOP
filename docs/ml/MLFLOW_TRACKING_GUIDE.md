# Local MLflow Tracking Guide

## 1. Local Experiment Store (`ml/phase10_mlflow.py`)

| Setting | Value |
|---|---|
| Tracking root | `mlruns/` (excluded from Git via `.gitignore`) |
| Experiment name | `ckd-agent-loop-v2-dev` |
| Experiment ID | `308803300337269109` |
| `FINISHED` runs | `22` |
| Preserved historical `FAILED` preflight runs | `3` |
| Total runs in local store | `25` |
| Controlled subprocess home | `runtime/mlflow_local_home` |

The `3` historical `FAILED` runs are preserved deliberately as audit evidence from Phase 10 preflight troubleshooting (zero predictive fits wasted on those preflights). Do not delete or rewrite them.

## 2. Subprocess Home Requirement

MLflow `2.22.5` calls `Path.home()` internally, which raises `RuntimeError` when a hardened subprocess environment strips both `USERPROFILE` and `HOME` on Windows. `ml/phase10_mlflow.py` / `ml/phase10_worker.py` resolve this by pointing controlled subprocess runs to the local isolated directory `runtime/mlflow_local_home`.

## 3. Read-Only Lineage Inspection (`ml/integration/tracking_adapter.py`)

Phase 11 and Phase 12 access `mlruns/` **strictly read-only**:
- `get_mlflow_lineage_record(...)` — returns a validated `MLflowLineageRecord` for a known run ID without creating or mutating runs.
- `verify_artifact_mlflow_ledger_correspondence(...)` — cross-checks `18/18` Phase 10 artifact index entries against local MLflow run records and the `106/106` closed genuine ledger.
- Failures propagate cleanly as `MLFLOW_LINEAGE_UNAVAILABLE` or `MLFLOW_LINEAGE_MISMATCH`.

## 4. Open Shared Decision

`DEC-15` (cross-member MLflow lineage contract and tracking URI ownership) remains **`OPEN`**. No remote MLflow server is configured or authorized.
