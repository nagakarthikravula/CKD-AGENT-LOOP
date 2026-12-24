# CKD Agent Loop — Shared Contract V4 Correction Report (`M1-M2-021`)

- **Baseline Status**: **V4 PROVISIONAL ML-FACING BASELINE** (do not claim permanent freeze or final three-member integration approval)
- **Authoritative Traceability Basis**: `M1-M2-015` (D01–D11, M1-V2-001–005) + `M1-V3-001`–`M1-V3-004`

---

## 1. M1-V3-001 through M1-V3-004 Findings & Resolutions

| Finding ID | Problem Identified | V4 Correction Implemented | Exact Code / Docs Locations | Limitations / Production Dependency |
|---|---|---|---|---|
| **M1-V3-001** | `validate_production_candidate_acceptance` allowed explicit `trusted_n_jobs` / `trusted_development_patient_count` to override `runtime_context`, and `bool()` coerced holdout authorization strings/ints. | Established `runtime_context` as single authoritative policy source when supplied (rejects conflicting explicit values, missing required attrs, non-strict-int counts, and non-bool holdout flags — zero `bool()` coercion in both acceptance and binding). Added optional identity/protocol/sample binding when exposed by `runtime_context`. Preserved scalar-only testing when `runtime_context=None`. | `shared/schemas.py` (`validate_production_candidate_acceptance`, `validate_request_result_binding`, `_validate_optional_runtime_context_bindings`) | Scalar-only mode does not prove trusted runtime origin; Member 1 `TrainingRuntimeContext` integration pending. |
| **M1-V3-002** | `max_active_attempt` parameter could let callers relax initial campaign retry limit beyond 2. | Enforced `checked_max_attempt <= MAX_ACTIVE_CAMPAIGN_ATTEMPT (2)` so callers can narrow but never relax the agreed active cap, while preserving general schema `attempt` bounds `1..10_000`. | `shared/schemas.py` (`validate_production_candidate_acceptance`) | Durable retry reservation & campaign accounting remain Phase 5 responsibilities. |
| **M1-V3-003** | Initial production boundary did not enforce active Optuna search ranges/steps (e.g., `random_forest` with `n_estimators=1000` passed acceptance). | Implemented reusable `validate_initial_agent_search_parameters(model_type, parameters, *, require_complete=True)` enforcing exact initial campaign bounds/steps/choices across all 4 models and requiring complete tunable parameters at `validate_production_candidate_acceptance`, while keeping general estimator domains (`validate_model_hyperparameters`, `validate_agent_hyperparameters`) separate. | `shared/hyperparameters.py` (`INITIAL_ACTIVE_SEARCH_REQUIRED_KEYS`, `validate_initial_agent_search_parameters`), `shared/schemas.py`, `shared/__init__.py` | Optuna sampler loop not yet implemented (Phase 7). |
| **M1-V3-004** | `split_manifest_id` used `validate_identifier` instead of canonical 64-char lowercase hex SHA-256 validation (`M1-M2-007`). | Switched `split_manifest_id` validation to `validate_sha256` across `ExperimentRequest`, `ArtifactProvenance`, `ArtifactManifest`, `CandidateResult`, and `StructuredError.safe_context`, updating fixtures and examples to deterministic synthetic SHA-256 digests. | `shared/schemas.py`, `tests/shared/conftest.py`, `docs/shared/examples/*.json` | Real split-manifest serialization & SHA-256 computation remain Member 1 responsibility. |

---

## 2. Corrected D01–D11 & M1-V2-001–005 Traceability

Updated in `docs/shared/member1_decision_matrix.json` per authoritative `M1-M2-015` numbering:
- `D01` Resolved hyperparameters; `D02` Parallelism; `D03` XGBoost gamma; `D04` Artifact & provenance; `D05` Fold partition consistency; `D06` Windows identifier collision policy; `D07` Numerical bounds; `D08` Brier score; `D09` Transformed feature metadata; `D10` StructuredError privacy; `D11` Metric tolerance.
- `M1-V2-001` Production-resolved config enforcement; `M1-V2-002` Runtime allocation ambiguity; `M1-V2-003` Atomic publication documentation; `M1-V2-004` Numerical policy; `M1-V2-005` Brier nullability.

*(Historical V3 package logs and `v3_implementation_report.md` in `M2_Shared_Contract_Review_V3.zip` remain untouched archival history.)*
