# Pending Architectural & Policy Decisions (`M1-M2-013`)

This document separates confirmed implementation remediations from **unapproved architectural/policy decisions** that must not be silently enforced without Member 1 and/or Member 3 agreement.

---

## 1. Windows Case-Insensitive Identifier Collision Strategy (`AUDIT-006`)

- **Current Contract State**: Preserved `[A-Za-z0-9][A-Za-z0-9._-]*` (`validate_identifier`) without silently forcing lowercase, preserving backward compatibility.
- **Risk on Windows NTFS**: Distinct contract identities such as `"audit-exp-001"` and `"AUDIT-EXP-001"` resolve to the same Windows directory (`<campaign_id>/<experiment_id>/attempt_NNN/`).
- **Required Trusted Runtime Behavior (Member 1 `ml/artifact_manager.py` & Member 2 ID Allocator)**:
  1. Maintain a case-folded uniqueness index (`id.casefold()`) per campaign/experiment/attempt registry.
  2. Before staging artifacts, check `(artifacts_root / campaign_id / experiment_id / f"attempt_{attempt:03d}")` existence using case-insensitive directory scan on Windows and fail closed (`ARTIFACT_FAILED`, `retryable=False`) if any case-variant directory already exists.
  3. Reserve attempt identities exclusively and create attempt directories/files atomically without overwrite (`mkdir(parents=True, exist_ok=False)` / `O_CREAT | O_EXCL` on target paths). Note: `os.replace` overwrites existing targets and does **not** independently guarantee no-overwrite semantics.
  4. New Agent-generated campaign and experiment identifiers must use lowercase ASCII at creation time (`docs/shared/runtime_responsibility_matrix.md`). Mixed-case IDs remain schema-valid for backward compatibility, so the schema-only `test_stage_c_case_insensitive_identifier_collision_risk_windows` test remains intentionally pending runtime enforcement.

---

## 2. Numeric Upper Bounds Decision Table (`AUDIT-008` — Resolved in V3)

In M1-M2-015 / M1-M2-016, Member 1 approved project-specific safety bounds across all unbounded fields. These are now **enforced in V3** (leaving only active campaign retry reservation and `gamma` runtime pinning cleanly separated from general Domain 1 support):

| Parameter / Field | V2 State | Approved V3 Bound | Rationale | Status | Owner |
|---|---|---|---|---|---|
| `attempt` (general schema) | `>= 1` | `1 <= attempt <= 10_000` | Prevents 100-digit path bloat (`test_stage_c_extreme_integer_overflow_rejected` now PASSES) | **Implemented V3** | M1 & M2 |
| `attempt` (active campaign) | N/A | `1 <= attempt <= 2` | Initial execution (`1`) + authorized retry (`2`); `> 2` rejected at `validate_production_candidate_acceptance` | **Implemented V3** | M2 Runtime + Contract |
| `random_forest.min_samples_split` | `>= 2` | `2 <= min_samples_split <= 21_000` | Bounds absurd ints against V2 train scale | **Implemented V3** | M1 & M2 |
| `random_forest.min_samples_leaf` | `>= 1` | `1 <= min_samples_leaf <= 10_500` | Bounds absurd ints against V2 train scale | **Implemented V3** | M1 & M2 |
| `random_forest.max_features` (int) | `>= 1` | `1 <= max_features <= 1_024` | Bounds absurd int feature counts | **Implemented V3** | M1 & M2 |
| `logistic_regression.C` | `> 0` | `(0, 1_000_000]` | Bounds extreme `1e308` float conditioning | **Implemented V3** | M1 & M2 |
| `xgboost` reg/child/scale weights | `>= 0` / `> 0` | `<= 1_000_000` | Bounds extreme `1e308` regularization weights | **Implemented V3** | M1 & M2 |

---

## 3. Brier Score & Transformed Feature Metadata Semantics (`AUDIT-010` — Resolved ML-Facing in V3)

1. **`MetricsReport.brier_score` on Non-Empty Slices (`sample_count > 0`)**:
   - **Resolved in V3 (`M1-V2-005`)**: Defined finite `brier_score` in `[0.0, 1.0]` is now required on all non-empty (`sample_count > 0`) `MetricsReport` instances, including single-class fold slices (`test_stage_e_brier_score_required_when_nonempty` now PASSES). Member 3 Judge calibration gate thresholds remain pending M3 alignment.
2. **`TransformedFeatureMetadata` Disjointness**:
   - **Resolved in V3**: Overlap between `dropped_constant_features` and `missing_indicator_features` is explicitly preserved as valid for authorized V2 predictors; blanket disjointness is not imposed.

---

## 4. Complete List of Pending Team Approvals (`AUDIT-012`)

| Item | Description | Required Approvers |
|---|---|---|
| **Resolved Estimator Allowlist** (`AUDIT-002`) | `validate_resolved_hyperparameters` allowing runtime-pinned `random_state` (`logistic_regression`, `random_forest`, `xgboost`) and `tree_method`, `eval_metric` (`xgboost`) | Member 1 |
| **XGBoost `gamma` Extension** | Finite nonnegative `gamma >= 0` in `shared/hyperparameters.py` (pre-existing extension absent from M1 provisional validator) | Member 1 |
| **Artifact / Provenance Field Split** | Allocation between `ArtifactManifest` (`artifact_sha256`, `manifest_uri`, `provenance_sha256`) and `ArtifactProvenance`, plus `<campaign_id>/<experiment_id>/attempt_NNN/` | Member 1 & Member 3 |
| **Safe Error Context Policy** (`AUDIT-007`) | `SAFE_ERROR_CONTEXT_KEYS` allowlist, per-key scalar types, UNC/POSIX path & credential/ID markers | Member 1 |
| **Metric Consistency Tolerance** | Provisional `METRIC_ABS_TOLERANCE = 1e-6` | Member 1 & Member 3 |
| **Complete Lineage API** (`AUDIT-009`) | Adoption of `validate_complete_candidate_lineage` (requiring `ArtifactProvenance` for `SUCCESS`) at orchestrator/Judge boundaries | Member 1 & Member 3 |
| **Runtime Containment & Storage** | `Path.resolve()`, symlink rejection, case-insensitive uniqueness (`AUDIT-006`), atomic no-overwrite, actual byte verification, trusted deserialization | Member 1 |
| **Member 3 Judge Contracts** | Authoritative `JudgeFeedback`, `JudgeVerdict`, `validate_candidate_judge_binding`, acceptance gates, `validation.csv` holdout policy, restricted final evaluation isolation | Member 3 (with M1 & M2) |
