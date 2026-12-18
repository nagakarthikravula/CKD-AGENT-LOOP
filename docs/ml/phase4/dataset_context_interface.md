# Phase 4 DatasetContext Interface & Mutation Protection

---

## 1. `DatasetContext` Contract (`ml/data_context.py`)

`DatasetContext` is a frozen dataclass (`@dataclass(frozen=True, init=False)`) constructed via `create_validated_dataset_context()` or direct construction, enforcing full structural, semantic, alignment, canonical-order, fingerprint, report-consistency, and provenance invariants inside `verify_integrity()` (with the historical static construction token removed in Phase 4.1).

### 1.1 Public Attributes & Properties

- **Identities & Provenance**: `dataset_version`, `feature_schema_version`, `target_schema_identity`, `feature_bundle`, `ordered_feature_names` (tuple of 37 strings), `raw_source_sha256`, `canonical_dataset_fingerprint`, `fingerprint_protocol_version`, `row_ordering_policy`, `partition_identity`, `row_count`, `patient_count`, `access_mode`, `validation_report`.
- **Row-Aligned Data Accessors (Defensive Copies)**:
  - `X -> pd.DataFrame`: 37 ordered predictors (`RangeIndex(0, row_count)`).
  - `y -> pd.Series`: `simulated_decline_5pct_12m` (`int64`, `{0, 1}`).
  - `groups -> pd.Series`: opaque `patient_id` strings (`object`).
  - `metadata -> pd.DataFrame`: `landmark_id`, `patient_id`, `prediction_month`, `split`.

---

## 2. Mutation & Stale-Fingerprint Protections

1. **Frozen Dataclass + Private Storage**: `_X`, `_y`, `_groups`, `_metadata` are private fields; property getters invoke `verify_integrity()` and return `.copy(deep=True)`.
2. **Stale-Fingerprint Prevention**: `verify_integrity()` verifies column order, shapes, index equality, unique `landmark_id`, `groups == metadata["patient_id"]`, and recomputes the canonical SHA-256 fingerprint against private storage, raising `DATA_CONTEXT_INVALID` on any mismatch.
3. **Limitation**: Python does not enforce OS memory protection on private `_X` attributes inside the same interpreter; `verify_integrity()` provides deterministic detection rather than hardware memory isolation.
4. **Non-Authorization**: Possessing a `DatasetContext` does **not** grant Phase 8 training authorization or Phase 5 real-data access.
