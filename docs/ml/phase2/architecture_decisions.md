# Phase 2 Architecture Decision Records (ADRs — Updated for Phase 2.1)

---

## ADR-001: Place Proposed Contracts in `ml/contracts_proposal.py` Instead of `shared/schemas.py`
- **Status**: **PROPOSED** (local working tree only; not committed/pushed to GitHub)
- **Context**: Inspection of `feature/1-ml-pipeline`, `main`, and `origin/feature/2-agent-loop` confirmed no shared schema exists yet on GitHub and Member 3's branch is not yet present.
- **Decision**: Define Pydantic v2 contracts under Member 1's namespace (`ml/contracts_proposal.py`) and leave `shared/` uncreated until Members 2 and 3 approve the shared schema.
- **Consequences**: Prevents unilateral breaking changes or competing `shared/schemas.py` implementations; requires a clean promotion step into `shared/schemas.py` once approved.

## ADR-002: Omit Unimplemented Phases 3–8 Module Stubs from `ml/`
- **Status**: **APPROVED (Member 1 Phase 2 Scope)**
- **Context**: Phase 2/2.1 targets architecture and shared contracts, whereas the approved roadmap assigns implementation to Phase 3 (dependencies/config), Phase 4 (data loader/validator), Phase 5 (preprocessing/grouped CV), Phase 6 (model factory), Phase 7 (evaluation metrics), and Phase 8 (reusable trainer).
- **Decision**: Create only `ml/__init__.py` and `ml/contracts_proposal.py` (with `train_candidate()` raising `NotImplementedError`). Do not create empty Phases 3–8 modules.
- **Consequences**: Repository state stays honest and avoids misleading reviewers into thinking later phases exist.

## ADR-003: Standardize on Pydantic v2 (`>=2.9,<3.0`) with Strict Immutability and Zero Silent Normalization
- **Status**: **PROPOSED** (compatible with Member 2's locked `pydantic==2.14.4`)
- **Context**: Cross-member boundaries require strict type safety, rejection of unknown fields, rejection of `NaN`/`Infinity`, rejection of whitespace/newline smuggling (`"id\n"`), and post-validation immutability.
- **Decision**: Use `_StrictContractModel` (`extra="forbid"`, `allow_inf_nan=False`, `str_strip_whitespace=False`, `frozen=True`) and `re.fullmatch` across identifiers, SHA-256 digests, Git commits, and hyperparameter names. Document the Python nested mutable collection limitation (`dict`/`list` fields) and recommend JSON round-trip (`model_validate_json(obj.model_dump_json())`) across boundaries.
- **Consequences**: Eliminates silent coercion, whitespace stripping bugs, and attribute mutation after validation.

## ADR-004: Separate Trusted Runtime Injection (`TrainingRuntimeContext`) and Protocol Registry from `ExperimentRequest`
- **Status**: **PROPOSED**
- **Context**: `ExperimentRequest` carries scientific/ML parameters while filesystem roots, protocol support lists, and CPU parallelism ceilings depend on host policy.
- **Decision**: Pass host paths, URIs, `allow_validation_holdout_scoring`, `max_allowed_n_jobs` (default `8`), and `supported_evaluation_protocol_versions` via `TrainingRuntimeContext`; reject unknown `evaluation_protocol_version` values and unbounded `n_jobs` (`-1`, `0`, strings, bools) at request validation.
- **Consequences**: Prevents silent execution under unrecognized protocol versions or unbounded resource allocation.

## ADR-005: Patient-Grouped `StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)`
- **Status**: **PROPOSED** (pending team approval & Phase 5 fold feasibility verification)
- **Context**: Phase 1 confirmed each of the 7,000 training patients has 3 correlated landmarks (`prediction_month` in `{0, 6, 12}`).
- **Decision**: Group all development CV splits strictly by `patient_id`, stratify by `simulated_decline_5pct_12m`, enforce canonical row sorting before fold assignment, and fingerprint fold membership with SHA-256 (`fold_fingerprint` in `ArtifactProvenance`).
- **Consequences**: Prevents patient-level leakage across folds and guarantees identical CV splits across competing model families.

## ADR-006: Retain `months_since_last_visit` in 37-Feature Input Contract; Drop Constant Columns Only Inside Training Fold
- **Status**: **PROPOSED** (guided by Phase 1 observation)
- **Context**: Phase 1 showed `months_since_last_visit == 0.0` across all 25,500 rows, while `feature_schema.json` v2.0 specifies 37 predictors.
- **Decision**: Keep all 37 predictors in `authorized_feature_names`; perform any constant-feature removal inside the training-fold-fitted pipeline and log it in `transformed_feature_metadata.dropped_constant_features`.
- **Consequences**: Preserves strict V2 input schema compliance while preventing division-by-zero or rank issues in linear scalers.

## ADR-007: Canonical Local Artifact Layout, `run_id` + `ArtifactProvenance` Binding, and Deferred MLflow URIs
- **Status**: **PROPOSED**
- **Context**: Phase 2 review showed `mlflow-artifacts://etc/...` and cross-run paths (`artifacts/wrong-run/...`) were previously accepted without an explicit `run_id` on `ArtifactManifest`.
- **Decision**: Add `run_id`, `evaluation_protocol_version`, `provenance_uri`, and `provenance_sha256` to `ArtifactManifest`; define `ArtifactProvenance` for `provenance.json`; enforce exact canonical `artifacts/<run_id>/<experiment_id>/pipeline.joblib` (deferring `mlflow-artifacts:/` URI acceptance until DEC-14 storage agreement); and explicitly require independent Phase 8 runtime `Path.resolve()` + symlink checks for filesystem containment.
- **Consequences**: Binds every artifact strictly to its run, experiment, and integrity-verified provenance without assuming host-specific paths.

## ADR-008: Confusion-Matrix Metric Consistency, Scope Isolation, and Cross-Contract Binding
- **Status**: **PROPOSED**
- **Context**: Synthetically rounded or corrupted metrics (`accuracy=1.0` on non-perfect confusion matrix), fold-mean vs pooled-OOF conflation, and mismatched request/result/judge bindings break autonomous selection integrity.
- **Decision**: Enforce confusion-matrix-derived consistency (`METRIC_CONSISTENCY_TOLERANCE = 1e-4`) and zero-denominator/single-class undefined rules in `MetricsReport`; separate `FoldSummaryMetrics` for fold-averaged summaries; provide `validate_request_result_binding()` and `validate_candidate_judge_binding()` (enforcing `dummy_prior` and `FAILED`/`INCONCLUSIVE` champion exclusion).
- **Consequences**: Ensures mathematically valid metrics, strict isolation of `restricted_final_evaluation`, and end-to-end contract integrity across Members 1, 2, and 3.
