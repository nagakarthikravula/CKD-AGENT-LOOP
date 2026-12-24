# Phase 2 Team Coordination & Shared-Contract Decision Matrix

> **Publication & Approval Notice**:
> - Latest GitHub commit on `feature/1-ml-pipeline`: `47c005ff9de6c48952b02f59b0c77e4ea696398e` (Phase 1 / 1.1).
> - All Phase 2 and Phase 2.1 contract proposals (`ml/contracts_proposal.py`, `docs/ml/phase2/*`, `tests/test_phase2_contracts.py`, `reports/ml/phase2/*`) exist **locally only** (uncommitted) and have **not** been pushed to GitHub.
> - No team-wide approval is fabricated here. Every proposed decision requires explicit review and sign-off from affected members before creating `shared/schemas.py` or `shared/mlflow_logger.py`.

---

## 1. Shared-Contract Decision Matrix Summary

*(Machine-readable authoritative source: `reports/ml/phase2/decision_matrix.json`)*

- **Total Decisions**: `20`
- **Approved**: `1` (`DEC-18`, inherited Phase 1 V2 dataset baseline)
- **Proposed**: `19` (`DEC-01`..`DEC-17`, `DEC-19`, `DEC-20`)
- **Conflicts / Blocked**: `0` / `0`
- **Blocking Decisions**: **`16`** (`DEC-01`..`DEC-11`, `DEC-14`, `DEC-15`, `DEC-17`, `DEC-19`, `DEC-20`)
- **Non-Blocking Decisions**: **`4`** (`DEC-12`, `DEC-13`, `DEC-16`, `DEC-18`)

| Decision ID | Proposed Decision | Responsible Owner | Members Affected | Existing Evidence | Approval Status | Blocking? | Required Resolution |
|---|---|---|---|---|---|---|---|
| **DEC-01** | Canonical shared schemas live in `shared/schemas.py`, promoted from `ml/contracts_proposal.py` | Joint (M1, M2, M3) | M1, M2, M3 | Local `ml/contracts_proposal.py`; no `shared/` on GitHub | `PROPOSED` | **Blocking** | M2 & M3 review and approve `shared/schemas.py` ownership & promotion PR |
| **DEC-02** | Contract schema version `"2.0.0"` (`extra="forbid"`, `allow_inf_nan=False`, `str_strip_whitespace=False`, `frozen=True`) | M1 (proposal) | M1, M2, M3 | `shared_contract_specification.md` | `PROPOSED` | **Blocking** | M2 & M3 confirm schema versioning, immutability, & strict field rejection |
| **DEC-03** | `ExperimentRequest` structure & `TrainingRuntimeContext` separation (host paths, protocol registry, `max_allowed_n_jobs`) | M1 & M2 | M1, M2, M3 | `ml/contracts_proposal.py`; M2 lockfile pins `pydantic==2.14.4` | `PROPOSED` | **Blocking** | M2 confirms `ExperimentRequest` covers Optuna trial dispatch & parallelism caps |
| **DEC-04** | `CandidateResult` structure (`SUCCESS` completeness, `FAILED` `StructuredError`, subset-vs-resolved hyperparameters) | M1 | M1, M2, M3 | `ml/contracts_proposal.py` | `PROPOSED` | **Blocking** | M2 & M3 confirm response fields, hyperparameter binding, & error handling |
| **DEC-05** | `JudgeFeedback` structure (`PASS`/`FAIL`/`INCONCLUSIVE`, champion eligibility gate) | M3 (proposal by M1) | M1, M2, M3 | `ml/contracts_proposal.py`; no M3 branch on GitHub yet | `PROPOSED` | **Blocking** | M3 owns & approves final `JudgeFeedback` fields, gate codes, & verdict semantics |
| **DEC-06** | Strict portable IDs `[A-Za-z0-9][A-Za-z0-9._-]{1,127}` (no whitespace/newlines/trailing `.`/OS reserved names); unique `experiment_id` per attempt | M1 & M2 | M1, M2, M3 | `artifact_and_mlflow_protocol.md` | `PROPOSED` | **Blocking** | M2 confirms ID generation guarantees uniqueness across trials & retry attempts |
| **DEC-07** | Dataset fingerprint algorithm: deterministic SHA-256 over the 11 authorized handover files | M1 | M1, M2, M3 | `reports/ml/phase1/dataset_inventory.json` | `PROPOSED` | **Blocking** | M1/M2/M3 agree on canonical manifest-hash calculation over `data/` files |
| **DEC-08** | CV protocol: `StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)` grouped by `patient_id` | M1 | M1, M2, M3 | Phase 1 confirmed 7,000 train patients x 3 landmarks `{0,6,12}` | `PROPOSED` | **Blocking** | M2 & M3 approve 5-fold grouped CV + seed 42; Phase 5 confirms fold feasibility |
| **DEC-09** | Primary candidate optimization metric: `auroc` on `development_cv_oof` | M1 & M2 | M1, M2, M3 | `data/README.md`, `metric_definitions.md` | `PROPOSED` | **Blocking** | M2 confirms Optuna objective metric; M3 confirms ranking vs multi-gate rules |
| **DEC-10** | `average_precision` (`sklearn.metrics.average_precision_score`) vs trapezoidal `AUPRC` naming | M1 & M3 | M1, M2, M3 | `data/README.md` cites `AUPRC`; `MetricsReport` uses `average_precision` | `PROPOSED` | **Blocking** | M1, M2, M3 confirm `average_precision_score` semantics and exact field name |
| **DEC-11** | `validation.csv` access policy: repeated search uses CV OOF only; holdout scoring gated (`allow_validation_holdout_scoring`) | Joint (M1, M2, M3) | M1, M2, M3 | `data/README.md`; `dataset_and_evaluation_protocol.md` | `PROPOSED` | **Blocking** | M2 & M3 agree when `validation.csv` may be scored (shortlist/Judge vs every trial) |
| **DEC-12** | Default decision threshold `0.5` for thresholded metrics | M1 | M1, M2, M3 | `metric_definitions.md` | `PROPOSED` | Non-blocking | Confirm `0.5` baseline default & whether Agent may request dev-CV thresholds |
| **DEC-13** | Calibration protocol (`none`, `sigmoid`, `isotonic` fitted strictly inside outer training folds; 10 ECE/MCE bins) | M1 | M1, M2, M3 | `metric_definitions.md` | `PROPOSED` | Non-blocking | Confirm internal grouped calibration CV fold count & `calibration_summary` bins |
| **DEC-14** | Canonical local artifact URI `artifacts/<run_id>/<experiment_id>/pipeline.joblib` (deferring `mlflow-artifacts:/` URIs) + `ArtifactManifest.run_id` & `provenance_sha256` | Joint (M1, M2, M3) | M1, M2, M3 | `artifact_and_mlflow_protocol.md`, `ml/contracts_proposal.py` | `PROPOSED` | **Blocking** | M1, M2, M3 approve `ArtifactManifest.run_id` + provenance linkage & cross-member transfer |
| **DEC-15** | MLflow run lifecycle & parent-child coordination (`ckd.run_id` tag vs explicit `mlflow_parent_run_id`) | M1 & M2 | M1, M2, M3 | `origin/feature/2-agent-loop` locks `mlflow==2.22.5` | `PROPOSED` | **Blocking** | M1 & M2 agree who creates parent run and how child candidate runs link across processes |
| **DEC-16** | Error codes (`StructuredError`) & `retryable` semantics for Agent retry loop | M1 & M2 | M1, M2 | `ml/contracts_proposal.py` | `PROPOSED` | Non-blocking | M2 confirms which `ErrorCode` values trigger Agent retry vs immediate abort |
| **DEC-17** | Champion eligibility protocol (`JudgeFeedback.verdict == PASS` & `eligible_for_champion_selection == True`; `dummy_prior` ineligible) | M2 & M3 | M1, M2, M3 | `ml/contracts_proposal.py` | `PROPOSED` | **Blocking** | M2 & M3 confirm champion eligibility rules & `dummy_prior` exclusion |
| **DEC-18** | Authorized V2 dataset contract (`37` predictors, `simulated_decline_5pct_12m`, `V2`, schema `2.0`, `clinical_validation: false`) | M1 (Phase 1) | M1, M2, M3 | Phase 1 `feature_manifest.json` & 45/45 passing tests | `APPROVED` (Phase 1 baseline) | Non-blocking | Inherited Phase 1 truth; preserve without modification |
| **DEC-19** | Supported evaluation protocol registry (`"v2-sgkf5-dev-1.0"`) & CPU parallelism ceiling (`max_allowed_n_jobs=8`) | M1 | M1, M2, M3 | `ml/contracts_proposal.py` (Phase 2.1) | `PROPOSED` | **Blocking** | M2 & M3 confirm protocol version registration & bounded `n_jobs` policy |
| **DEC-20** | Member 2 campaign/trial/retry ID mapping (`campaign_id`, `trial_number`, retry attempt -> `run_id`, `experiment_id`, `mlflow_run_id`) | M2 & M1 | M1, M2, M3 | Section 2 compatibility mapping below | `PROPOSED` | **Blocking** | M2 confirms whether optional `campaign_id` / `trial_number` fields are needed in `ExperimentRequest` |

---

## 2. Proposed Identifier Hierarchy & Member 2 Compatibility Mapping (`DEC-20`)

Existing contract fields (`run_id`, `experiment_id`, `mlflow_run_id`) are **preserved without unilateral renaming**:

| Concept | Owner | Proposed Mapping / Role | Uniqueness & Immutability Rule |
|---|---|---|---|
| `campaign_id` | Member 2 | Multi-session optimization campaign identifier (proposed optional metadata/tag `ckd.campaign_id`; groups 1 or more `run_id`s) | Unique per human-initiated campaign |
| `run_id` | Member 2 (passed to M1 & M3) | Single autonomous optimization session / parent MLflow run (`ExperimentRequest.run_id`, `CandidateResult.run_id`, `ArtifactManifest.run_id`, `JudgeFeedback.run_id`) | Portable safe ID (`2..128` chars); scopes artifact directory `artifacts/<run_id>/` |
| `trial_id` / Optuna `trial_number` | Member 2 | Optuna trial index within a study; mapped deterministically into `experiment_id` (e.g., `t0007`) | Unique within an Optuna study; retry of same trial increments attempt suffix |
| Retry attempt identity | Member 2 | Retry counter encoded in `experiment_id` (e.g., `exp-t0007-a01`, `exp-t0007-a02`) | **Every retry must use a new `experiment_id`** so immutable artifacts are never overwritten |
| `experiment_id` | Member 2 (enforced by M1 & M3) | Unique candidate execution identifier (`artifacts/<run_id>/<experiment_id>/`) | Unique within `run_id`; portable safe ID |
| `mlflow_run_id` | Member 1 (via MLflow) | Backend tracking run UUID created when Member 1 logs the candidate execution | Unique per MLflow candidate run (`[A-Za-z0-9_-]{1,128}`) |

---

## 3. Prepared Coordination Message for Members 2 & 3 (Draft — Not Sent)

> **To**: Member 2 (Autonomous Agent Engineer) & Member 3 (Independent Judge Engineer)  
> **From**: Member 1 (ML Pipeline Engineer)  
> **Subject**: Phase 2.1 Hardened Shared-Contract Proposal & Integration Alignment (`CKD-AGENT-LOOP`)
>
> Hi team,
>
> Phase 2.1 hardened ML Pipeline architecture and proposed Pydantic v2 contracts are ready locally for review on branch `feature/1-ml-pipeline` (`ml/contracts_proposal.py` and `docs/ml/phase2/`, uncommitted pending team alignment; GitHub remains at Phase 1.1 commit `47c005ff`). Because `shared/schemas.py` and `shared/mlflow_logger.py` do not yet exist on `main` or `feature/2-agent-loop`, no unilateral changes were written to `shared/`. The proposal aligns with `pydantic>=2.9,<3.0` / `mlflow>=2.17,<3.0` from `origin/feature/2-agent-loop:requirements-agent-lock.txt`.
>
> Please review and confirm the **16 blocking items** (`DEC-01`..`DEC-11`, `DEC-14`, `DEC-15`, `DEC-17`, `DEC-19`, `DEC-20`) in `reports/ml/phase2/decision_matrix.json` before we freeze `shared/schemas.py` and begin Phase 3:
> 1. **Shared Ownership & Strictness (`DEC-01`, `DEC-02`, `DEC-19`)**: Approve promoting `ml/contracts_proposal.py` (schema `"2.0.0"`, `extra="forbid"`, `allow_inf_nan=False`, `str_strip_whitespace=False`, `frozen=True`, protocol version registry `"v2-sgkf5-dev-1.0"`, and `n_jobs` cap `8`) into `shared/schemas.py`?
> 2. **Request, Campaign/Trial IDs & Retries (`DEC-03`, `DEC-06`, `DEC-20`)**: Confirm `ExperimentRequest` fields, strict portable ID rules (no whitespace/newlines/trailing `.`), unique `experiment_id` per retry attempt, and whether optional `campaign_id` / `trial_number` fields should be added before freezing `shared/schemas.py`.
> 3. **Result, Artifacts, Provenance & Judge (`DEC-04`, `DEC-05`, `DEC-14`, `DEC-17`)**: Approve `ArtifactManifest.run_id` + `provenance_uri`/`provenance_sha256` linkage to `provenance.json`, canonical `artifacts/<run_id>/<experiment_id>/pipeline.joblib` (deferring `mlflow-artifacts:/` URIs until storage agreement), `JudgeFeedback` semantics, and `dummy_prior` champion exclusion.
> 4. **Dataset Fingerprint, CV & Metric Semantics (`DEC-07`, `DEC-08`, `DEC-09`, `DEC-10`, `DEC-11`)**: Confirm 11-file canonical dataset fingerprint, 5-fold `StratifiedGroupKFold(random_state=42)` grouped by `patient_id`, `auroc` on `development_cv_oof` as primary objective, `average_precision_score` (`average_precision`) semantics, and gated `validation.csv` holdout access.
> 5. **MLflow Lifecycle (`DEC-15`)**: Confirm parent/child run ownership (`ckd.run_id` tag vs explicit `mlflow_parent_run_id`) and `shared/mlflow_logger.py` ownership.
>
> Thanks! Once aligned, we can promote the approved contracts to `shared/` and begin Phase 3 (Dependencies and configuration).
