# Phase 4 Dataset Loader & Validator Architecture

> **Status**: Member 1 local Phase 4 implementation (`ml/data_*.py`, `ml/dataset_fingerprint.py`). Not an authoritative `shared/` contract. Real V2 dataset execution remains withheld until an OS-isolated execution boundary is established (`M1-P4-001`).

---

## 1. Module Decomposition & Dependency DAG

```text
ml/config/ (Phase 3.1)   ml/data_errors.py
         \                     /
          +--> ml/data_access.py
          |          |
          +--> ml/dataset_fingerprint.py
                     |
               ml/data_context.py
                     |
               ml/data_validator.py
                     |
               ml/data_loader.py
                     |
         scripts/verify_development_dataset.py
```

All dependencies are strictly acyclic (`0` circular imports) and isolated from `optuna`, `mlflow`, `sklearn`, `xgboost`, `shared/`, Agent, and Judge modules.

---

## 2. Public Local Interfaces

| Module | Symbol & Signature | Input -> Output | Exceptions | Access Preconditions & Side Effects | Ownership & Future Deps |
|---|---|---|---|---|---|
| `ml/data_loader.py` | `load_development_data(config: DevelopmentConfig, *, access_context: DevelopmentAccessContext, verify_source_schemas: bool = False, require_3_landmarks_per_patient: bool = True) -> DatasetContext` | Validated config + access context -> frozen `DatasetContext` | `DataPipelineError` (`DATA_*`) | Real mode requires `AUTHORIZED_V2_DEVELOPMENT` + `verify_development_os_isolation()` pass; reads authorized source once into memory; zero dirs/models/MLflow created | Member 1; consumed by Phase 5 (`split_manager`, `preprocessing`) & Phase 8 (`trainer`) |
| `ml/data_validator.py` | `validate_development_data(dataset_context: DatasetContext) -> DatasetValidationReport` | `DatasetContext` -> frozen `DatasetValidationReport` | `DataPipelineError` (`DATA_CONTEXT_INVALID`, etc.) | Calls `verify_integrity()`; zero filesystem reads | Member 1; consumed by Phase 5 & Phase 8 |
| `ml/dataset_fingerprint.py` | `compute_dataset_fingerprint(dataset_context: DatasetContext) -> str` | `DatasetContext` -> 64-hex SHA-256 string | `DataPipelineError` (`DATA_FINGERPRINT_ERROR`, etc.) | Calls `verify_integrity()`; deterministic; zero network/disk writes | Member 1; provisional until Shared V5 (`DEC-07`) |
| `ml/data_access.py` | `issue_authorized_v2_access_context(config: DevelopmentConfig, *, project_root: Path) -> DevelopmentAccessContext` | Config + root -> `DevelopmentAccessContext` | `DataPipelineError` (`DATA_ACCESS_DENIED`) | Runs `verify_development_os_isolation()`; fails closed if prohibited siblings exist under shared OS user | Member 1; Phase 8 trusted runtime |
| `ml/data_access.py` | `build_synthetic_access_context(...) -> DevelopmentAccessContext` | Ephemeral synthetic fixture metadata -> `DevelopmentAccessContext` | `DataPipelineError` | Restricted to `SYNTHETIC_TEST_HARNESS` provenance and non-prohibited filenames | Member 1 tests/CLI |

---

## 3. Fail-Closed Execution Guarantees

- No module performs filesystem reads at import time.
- `load_development_data()` never returns an unvalidated `DatasetContext`.
- Strict UTF-8 decoding and `csv.reader(..., strict=True)` run on the exact SHA-256-verified byte snapshot in memory (`VerifiedSourceSnapshot`).
