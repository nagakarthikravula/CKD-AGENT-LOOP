# CKD Agent Loop — Independent Judge Evaluator Questions & Answers

- **Document Title:** M3 Final Judge Evaluator Questions and Answers
- **Member Identity:** Praveen Kumar — Member 3, Independent Judge Engineer (Virtusa Jatayu Season 6 / Virtusa Jatayuvu)
- **Purpose:** Equip Member 3 with 26 accurate, concise, evidence-grounded answers for the final project evaluation panel, explicitly separating currently implemented/synthetically verified behavior from Gate B–E design intent.
- **Current Applicability:** Grounded in `M3-A12`..`M3-A22`, `M3_Judge_Contract_Proposal_V2/`, and `M3_A17_1_Independent_Judge_Foundation_Hardening/`.
- **Source Evidence References:** All 9 `M3-A23` source baselines (`contracts/*.py`, `judge_foundation/*.py`, `GATE_A_*`, `M3_Step1_*`, `M3_A15`, `M3_A18`..`M3_A22`).
- **Known Limitations:** Zero live integrated execution, zero genuine patient/holdout data evaluated, and zero clinical validation completed as of `M3-A23`.
- **Remaining Dependencies:** `BLK-R2-02`/`CP03` R2 closure, `M1-A28`, `Standalone V6` fixes, `DEC-14` & `DEC-15` closures, Gate B–E authorizations.

---

### Q1. Why do we need a separate Independent Judge instead of letting the Agent or ML pipeline evaluate models?
**Answer:** In an optimization loop, if the same agent that proposes hyperparameters also evaluates validation/holdout data or modifies selection rules, it creates **evaluation leakage** and **adaptive overfitting**. Separating Member 3 (Judge) guarantees that model admissibility, metric verification, freeze validation, and final holdout scoring are isolated from candidate generation (**design architecture verified in Gate A; runtime cross-member enforcement awaits Gate B/C**).

### Q2. Why is training accuracy (or training fold CV alone) insufficient?
**Answer:** High training or development-fold accuracy can result from overfitting, data leakage, or miscalibrated probabilities on rare classes. Our independent evaluation computes `12` binary probability metrics (`AUROC`, tie-aware step `Average Precision`, `Brier`, `precision`, `recall`, `specificity`, `balanced_accuracy`) plus non-fitting calibration diagnostics (`ECE`, `MCE`, `BSS`) against a frozen dummy baseline (`SYNTHETICALLY_VERIFIED` in `judge_foundation/metrics.py`; production use awaits Gate D).

### Q3. How is data and feedback leakage prevented during development optimization?
**Answer:** Two layers block leakage: (1) architectural data isolation—validation and final holdout datasets stay outside Member 1/2 access, and (2) strict public DTO redaction. In `judge_foundation/privacy.py`, only `14` allowlisted keys pass `SYNTHETIC_FIELD_SCHEMA_SPEC`, while `contracts/final_evaluation.py` and `judge_gateway.py` restrict public responses to coarse outcomes and explicitly reject `49` sensitive fields such as patient IDs, raw arrays, predictions, probabilities, confusion matrices, or holdout scores (**verified in synthetic and structural test suites**).

### Q4. What is "independent validation" in this architecture?
**Answer:** Independent validation (`evaluation_scope = "VALIDATION"`) is a Member 3–owned check requested via `JudgeRequest` (`6` fields) where the Judge receives an immutable candidate artifact reference, verifies digest/path integrity, recomputes metrics and gate consistency (`G01`–`G14`), and returns only redacted `ReleasedValidationFeedback` (`judge_gateway.py`). In `M3-A23`, structural contracts and synthetic validation primitives exist locally, while live operational validation awaits Gate D (`GOV-06`).

### Q5. How is restricted final evaluation protected from tampering or repeated peeking?
**Answer:** `final_evaluation.py` defines dedicated `FinalEvaluationRequest` (`FINAL` scope only), `PrivateFinalEvaluationRecord` (`18` fields including `final_dataset_identity` and `22` `FinalGateResult` diagnostics), and minimal `PublicFinalEvaluationResult` (`12` fields, `4` coarse terminal codes). Gate E (`PROPOSED_NOT_IMPLEMENTED`) requires single-use durable allowance fencing (`GOV-09`), physical store/dataset isolation (`DEC-15`), `F01_OPTIMIZATION_CLOSURE`, and `SB-01`/`SB-02` retrieval guards so holdout scores never leak to the optimizer.

### Q6. How are repeated or duplicate evaluation requests prevented?
**Answer:** `judge_foundation/ledger.py` uses SQLite WAL-mode `BEGIN IMMEDIATE` transactions with `UNIQUE(idempotency_key)` slot accounting (`SYNTHETICALLY_VERIFIED`). Identical `operation_id` + `idempotency_key` + `payload_sha256` returns `"DUPLICATE_REPLAY"` without consuming capacity, whereas reusing a key with a modified payload triggers `JF_LEDGER_CONFLICT`. Interrupted runs are moved by `ledger_recovery.py` to `RECONCILIATION_REQUIRED` to block automatic re-execution. Production `SB-01`/`SB-02` operational ledgers will adapt this pattern in Step 2.6 (`CF-13`).

### Q7. How does the Autonomous Agent receive evaluation feedback?
**Answer:** Structurally through `contracts/judge_gateway.py` (`JudgeEvaluationAcknowledgement` -> `JudgeFeedbackRetrievalRequest` -> `JudgeFeedbackRetrievalResult` -> `ReleasedValidationFeedback`). The Agent never reads `PrivateFinalEvaluationRecord` or raw `JudgeFeedback` internal details; it sees only coarse `execution_status`, `verdict`, `eligible_for_champion_selection`, and `audit_reference` (**structural contracts tested; live gateway port awaits Step 2.6 / Gate B–C**).

### Q8. How are candidate models compared, and why pair with a dummy baseline?
**Answer:** `contracts/frozen_candidates.py` pairs `FrozenChampion` with `FrozenBaseline` (`validate_frozen_candidate_pair`) using identical `dataset_fingerprint`, protocol versions, validation scope, and compatible `decision_threshold` (`0.5` exact in `InitialCampaign*`). `judge_foundation/policy.py` enforces `BaselineComparisonRule` (e.g., `syn_beat_dummy_auroc > 0.05`). Comparing against a frozen dummy baseline proves the candidate provides genuine predictive signal over trivial prevalence/baseline predictions.

### Q9. What is "artifact integrity" and why isn't a SHA-256 check enough by itself?
**Answer:** In `judge_foundation/artifact_integrity.py`, artifact integrity verifies conservative ASCII POSIX path containment (blocking `..`, ADS `:`, schemes, UNC, and Windows reserved stems), strict `Sha256Hex` (`\A[a-f0-9]{64}\Z`), reparse/symlink rejection via fail-closed `os.lstat()`, and `(st_dev, st_ino)` file-descriptor stability during bounded reads (`SYNTHETICALLY_VERIFIED`). However, as codified in `M3-A15` and `ArtifactVerificationResult`, **SHA-256 only proves bit-identity**—it explicitly keeps `origin_authenticated=False` and `deserialization_authorized=False` because loading untrusted `.joblib` files poses arbitrary-code-execution risk until trusted origin + deserialization gating (`DEC-14 Option B` / Gate D) passes.

### Q10. What is provenance, and why does Member 3 distinguish `manifest_sha256` from `split_manifest_id` and `provenance_sha256`?
**Answer:** Provenance records exact training dataset split identity, config parameters, dependency versions, and training lineage. During `M3-A15` (`F-A27-03`), we proved that sharing a `Sha256Hex` format never means interchangeability: `manifest_sha256` hashes a handover transfer bundle, `split_manifest_id` identifies dataset fold boundaries, `effective_config_sha256` hashes runtime config, and Gate A canonical `provenance_sha256` (`NV1`–`NV8`) hashes structured candidate lineage. Keeping them separate avoids silent lineage forgery.

### Q11. What is the role of MLflow, and why can't MLflow act as the Judge's security boundary?
**Answer:** Under `DEC-15` (`PENDING_COLLECTIVE_APPROVAL`), MLflow provides **supplementary telemetry**: Member 1 logs development pipelines (`ckd-agent-loop-v2-dev` ID `308803300337269109` with `25` preserved legacy runs), while Member 3 exclusively owns official evaluation `mlflow_run_id` inside an isolated evaluation store (`ckd-agent-loop-official-eval`). As documented in `M3-A15` `M3_A15_DEC15_Independent_Technical_Disposition.md`, an MLflow experiment name is **not** a security boundary; real filesystem/DB ACLs, physical `VALIDATION` vs `FINAL` store split, and authoritative SQLite durable ledgers (`SB-01` / `SB-02`) govern all allowances and verdicts.

### Q12. What happens when an evaluation fails or crashes mid-execution?
**Answer:** Every failure fails closed. Structural contract errors raise domain `ValueError` subclasses (`JudgeGatewayValidationError`, `FinalEvaluationContractValidationError`, etc.) without mutating state. In `judge_foundation/`, invalid math raises `JF_INVALID_INPUT` / `JF_METRIC_MISMATCH` wrapped via `sanitize_exception_message`, policy failures yield `SYNTHETIC_FAIL`, and crashes leave ledger state in `RUNNING` or `INTERRUPTED`, which `ledger_recovery.py` locks into `RECONCILIATION_REQUIRED` rather than silently retrying.

### Q13. What happens when caller `authorization_id` is missing, malformed, or untrusted?
**Answer:** Under Gate A `M3-A10 V1.1` and `SB-01` (`GATE_A_SB01_SB02_QUALIFICATION_REGISTER.md`), Stage-1 trusted authorization verification executes **before** ordinary decision tables across all 5 retrieval surfaces. Unauthorized callers receive deterministic `P1` denial (`REJECTED / NOT_APPLICABLE / RETRIEVAL_DENIED`, `digest=null`, `public_result=null`, `actionable_approved_ref=False`). Also, per `F-A27-05`, Member 1/2's predictive `reservation_id` is never accepted as Judge `authorization_id` (**spec closed in Gate A; runtime enforcement `ITEST-15` awaits Gate B**).

### Q14. What happens when an artifact identity, URI, or SHA-256 differs from expected values?
**Answer:** Binding helpers (`validate_artifact_identity_binding`, `validate_request_private_record_binding`, etc.) immediately reject mismatched `(campaign_id, experiment_id, attempt)`, URI, or digest fields, while `verify_synthetic_file_identity` fails closed with `FoundationIntegrityError` (`JF_INTEGRITY_FAILURE`) on byte-size mismatch, SHA-256 mismatch, unexpected files in strict manifests, or changed `(st_dev, st_ino)` (`SYNTHETICALLY_VERIFIED` in `tests/security/test_artifact_integrity_and_path_safety.py`).

### Q15. How are contradictory persisted states handled during public retrieval (`SB-01` & `SB-02`)?
**Answer:** Under `M3-A10 V1.1` and `M3-A12` (`SB-01` & `SB-02`), Stage 1 runs raw contradiction guards (`IMP-01`–`IMP-05`) before normalized observations enter Stage 2 (`RETRIEVAL_DECISION_TABLE_V1.json`). Specifically for `SB-02` (`IMP-05` interrupted contradiction), when `secondary_proof_available=True`, the Judge must return `RECONCILIATION_REQUIRED / NOT_APPLICABLE / FINAL_RESULT_RECONCILIATION_REQUIRED` with `digest=null`, `public_result=null`, and non-actionable ref—never disclosing an unverified or contradictory approval (**`48/48` spec tests verified in `M3-A10-R02`; runtime `ITEST-09`–`18` deferred to Gate B**).

### Q16. What are `DEC-14` and `DEC-15`?
**Answer:** Both are cross-member architectural decisions currently `OPEN` (`PENDING_COLLECTIVE_APPROVAL`):
- **`DEC-14` (Artifact Handover Strategy):** Member 3 conditionally supports **Option B**—a portable artifact manifest plus separately authorized binary transfer where the Judge independently recomputes SHA-256 and size, verifies trusted producer origin and runtime pins, and isolates legacy opaque M1 references (`Alternative A`, `production_lineage_eligible=False`) from new campaign paths.
- **`DEC-15` (Tracking Separation):** Separates Member 1's development experiment (`v2-dev`), Member 2's execution lineage `(campaign_id, experiment_id, attempt, run_id)`, and Member 3's isolated evaluation tracking store, keeping `25` historical M1 runs untouched and preserving SQLite ledgers as source of truth.

### Q17. Why are shared contracts versioned (V4 wire `1.0.0` vs V5 wire `2.0.0`)?
**Answer:** Versioning prevents silent wire-format drift across independently developed ML, Agent, and Judge components. Today's authoritative shared baseline remains **Shared V4 (`wire 1.0.0`)**, while Member 3's proposal uses provisional `"1.0.0"` and our Gate A specs (`M3-A07 V1.1`–`M3-A10 V1.1`) define target **Shared V5 (`wire 2.0.0`)**. Explicit producer/family/version dispatch (`REM-12`) rejects mismatched schemas cleanly instead of silently guessing defaults (which caused Phase 11 checksum mismatches in V4).

### Q18. What is currently implemented on the Judge side vs only specified/proposed?
**Answer:**
- **Implemented & Verified within Offline Scope:** `11` provisional contract modules (`2,134` historical passing tests), `12` hardened synthetic foundation modules (`125/126` pytest pass, `1` unprivileged Windows symlink skip), and closed Gate A `4`-archive specs (`48/48` `A10-R02` spec checks).
- **Proposed / Not Yet Implemented:** Shared V5 (`2.0.0`) wire convergence (`CF-11`), migration of provisional contracts into Step 2.6 (`CF-12`), the `8` production runtime adapters (`CF-13`), operational `SB-01`/`SB-02` SQLite persistence, `DEC-14` transfer runtime, `DEC-15` eval MLflow store, official validation, and restricted final evaluation.

### Q19. What remains to be integrated across Members 1, 2, and 3?
**Answer:** In strict dependency order: (1) Resolve `M3-A22` `BLK-R2-02`/`CP03` external R2 paperwork defect -> issue Controlled R2 Release (`currently WITHHELD`); (2) Activate & complete `M1-A28` (inspecting unavailable `ml/integration/judge_adapter.py`); (3) Fix Agent `Standalone V6` residuals (`controller.py` SQL `attempts` query, `registry.py` open-session fallback, stage-scoped tracking test); (4) Close `DEC-14` & `DEC-15`; (5) Authorize **Gate B** to implement Shared V5 (`2.0.0`) + Judge Step 2.6 (`CF-01`..`CF-13`) and run `ITEST-01`..`ITEST-18`; then advance sequentially through Gates C, D, and E.

### Q20. What concrete evidence proves Member 3's contribution?
**Answer:** Verifiable, hash-bound deliverables across local workspaces: `M3_Judge_Contract_Proposal_V2` (`48` non-cache files, `11` modules, `302` test definitions, `step_2_5_8_regression_results.txt`), `M3_A12` formal Gate A closure archive (`4` chained overlays + `A10-R02` evidence), `M3_A17.1` V2 implementation & evidence ZIPs (`125/126` pytest + JSON/CSV audit matrices), and independent verification archives `M3-A13.1`, `M3-A14`, `M3-A15`, `M3-A18`, `M3-A19`, `M3-A20-R1`, `M3-A21`, and `M3-A22` (plus consolidated `M3-A23`).

### Q21. How is the Judge tested, and how do we ensure tests aren't circular?
**Answer:** Testing combines three layers: (1) `2,134` structural/adversarial Pydantic contract tests (including `49` leaked fields and impossible leap-second/date rejections), (2) `126` isolated unit, security, thread/subprocess crash-recovery, and synthetic integration tests (including hand-calculated metrics, combinatorial AUROC, and asymmetric `5`-sample/`6`-sample confusion-matrix swap detection `A17-Q05`), and (3) `8,192` combinatorial state-table proofs in `M3-A10-R02`. Known testing limitations (`QUAL-01` absent `sklearn`, `QUAL-02` unprivileged symlink skip, `AC06` script label fixes) are documented openly in `M3_Final_Judge_Verification_Performance_Summary.md`.

### Q22. What are the current technical limitations of the Judge system?
**Answer:** Key recorded limitations are: (a) Provisional `v1.0.0` omits Shared V5 fields (`artifact_role`, `artifact_size_bytes`, `production_lineage_eligible`, `ApprovalUsability`, `completed_at_utc`, `frozen_pair_digest`); (b) Synthetic `judge_foundation/` relies on `14`-field synthetic schemas rather than live Shared V5; (c) Cross-verification against `numpy`/`scikit-learn` (`QUAL-01`, notably single-class AP `None` vs `0.0`) awaits Gate B CI; (d) Real OS symlink testing was skipped without Windows symlink privilege (`QUAL-02`), and kernel locks (`GAP-03` TOCTOU) are needed at Gate D; (e) `ml/integration/judge_adapter.py`, `M2-A34` standalone authorization text, and application-integration specs were unavailable locally (`NOT_VERIFIED`).

### Q23. Is the CKD Agent Loop clinically validated?
**Answer:** **No.** Neither the Judge components nor the overall CKD Agent Loop system is clinically validated. Zero real patient data or clinical holdout datasets were evaluated during `M3-A15`–`M3-A23`, and historical predictive development attempts remain capped at `47` used / `60` ceiling (`0` additional fits authorized).

### Q24. How will the downstream clinical or UI application safely consume the approved model?
**Answer:** Under our **proposed** post-Gate E boundary (`M3_Final_Judge_Architecture_Document.md` Diagram 8 — `PROPOSED_NOT_IMPLEMENTED`, `NOT_VERIFIED` locally), the application must **never** load artifacts directly from development folders or MLflow. It may load a model **only** after verifying a public `FINAL_APPROVED` `PublicFinalEvaluationResult` (`ApprovalUsability=USABLE`), confirming `artifact_sha256` against the signed `frozen_pair_digest`, and failing closed if status is `WITHHELD`, `REJECTED`, or `RECONCILIATION_REQUIRED`.

### Q25. Why wasn't `M3-A17.2` needed, and how are Step 1 findings handled without losing them?
**Answer:** During Step 1 acceptance finalization, all core synthetic findings (`A17-F01`–`A17-F05`) were resolved within synthetic scope in `M3-A17.1` (`125/126` pass), so user governance declared `M3-A17.2 = NOT_REQUIRED` while locking all residual production/platform items (`CF-01`–`CF-13`, `QUAL-01`–`QUAL-04`, `AC01`–`AC06`) into formal Step 2 / Gate B carry-forward registers rather than silently dropping them.

### Q26. What are the immediate next development steps after `M3-A23`?
**Answer:** (1) Resolve `M3-A22` `BLK-R2-02`/`CP03` to unblock Controlled R2 Release; (2) Execute `M1-A28` static compatibility check on Member 1's actual `ml/integration` source; (3) Fix Member 2's Standalone V6 residuals (`controller.py`, `registry.py`, stage-scoped test); (4) Collectively approve `DEC-14` (`Option B`), `DEC-15`, and Shared V5 (`2.0.0`) under Gate B authorization; (5) Implement Judge Step 2.6 (`CF-01`..`CF-13`) and pass `ITEST-01`..`ITEST-18` before proceeding to Gates C, D, and E.
