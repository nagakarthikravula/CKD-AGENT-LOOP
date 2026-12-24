# CKD Agent Loop — Independent Judge Integration Readiness Plan

- **Document Title:** M3 Final Judge Integration Readiness Plan
- **Member Identity:** Praveen Kumar — Member 3, Independent Judge Engineer (Virtusa Jatayu Season 6 / Virtusa Jatayuvu)
- **Purpose:** Specify every Judge-side architectural, schema, adapter, verification, and governance dependency needed to advance safely from the closed Gate A specification baseline through Gate B, Gate C, Gate D, Gate E, and future application consumption.
- **Current Applicability:** Pre-Gate B readiness plan (`BLOCKED_PENDING_PREREQUISITE` / `PENDING_COLLECTIVE_APPROVAL` for implementation gates). Preserves Gate A closed (`GATE_A_FORMALLY_CLOSED`), Gate B open, `DEC-14` & `DEC-15` open, Controlled R2 release `WITHHELD`, `M1-A28` `INACTIVE`, `Standalone V6` qualified prep candidate (`V7: SUSPENDED`), and predictive accounting `47` used / `60` ceiling (`0` additional fits).
- **Source Evidence References:**
  - `M3_A12_Collective_GateA_Closure/finalized_deliverables/` (`GATE_A_FINAL_13_ITEM_COLLECTIVE_DISPOSITION.csv`, `GATE_B_PREREQUISITES_AND_AUTHORIZATION_BOUNDARY.md`, `GATE_A_SB01_SB02_QUALIFICATION_REGISTER.md`)
  - `M3_Step1_Acceptance_Finalization/` (`M3_Step1_Remaining_Dependency_Register.json`, `M3_Step2_Judge_Carry_Forward_Requirements.csv`, `M3_Step1_Independent_Acceptance_Qualification_Supplement_V1.md`)
  - `M3_A15` reports (`F-A27-01..08`, `REM-01..14`, `DEC-14`, `DEC-15`, `SharedV5_Scope_Assessment.md`)
  - `M3_A21` (`V6` verification) and `M3_A22` (`R2` final assessment)
- **Known Limitations:** Member 3 cannot unilaterally approve Shared V5 (`2.0.0`), close `DEC-14`/`DEC-15`, release Member 2's R2 archive, activate `M1-A28`, or access missing local application-integration/`M2-A34` specifications (`NOT_VERIFIED` locally).
- **Remaining Dependencies:** Detailed exhaustively in Section 4 (`EXT-DEP` / `CF` integration matrix).

---

## 1. Readiness Baseline by Governance Pillar

| Integration Pillar | Current Verified State | Classification | Primary Blocker / Gate to Advance |
|---|---|---|---|
| **Gate A Specification Alignment (`M3-A07 V1.1`–`M3-A10 V1.1`, `M3-A12`)** | `13/13` items collectively accepted (`SB-01` & `SB-02` qualifications bound) | `IMPLEMENTED_AND_VERIFIED_WITHIN_SCOPE` | Closed at specification level; runtime enforcement deferred to Gate B |
| **ML Compatibility (`M1-A27` & `M3-A15`)** | `F-A27-01..08` characterized; `18` legacy pipelines marked `production_lineage_eligible=False`; `ml/integration/judge_adapter.py` unavailable locally (`M1-SRC-MISSING-9-FIELDS`) | `STATICALLY_ASSESSED` | R2 release & `M1-A28` activation; Shared V5 + `DEC-14` (`Option B`) |
| **Agent R2 & Standalone V6 (`M3-A21`, `M3-A22`)** | `R2 V4.zip` Python sources `17/17` verified & disclosure-clean; `BLK-R2-01` & `03` resolved; `BLK-R2-02=PARTIALLY_RESOLVED` / `CP03=FAIL`; V6 has `controller.py` SQL bug & `registry.open_campaign_session` omission | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` / `STATICALLY_ASSESSED` | Scoped waiver or M2 external CSV patch for `CP03`; V6 residual fixes before Gate C |
| **Judge Provisional & Synthetic Assets (`V2` + `A17.1`)** | `31` concrete models (`2,134` historical items) + `12` hardened synthetic modules (`125/126` pytest) ready for Step 2.6 migration | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` / `SYNTHETICALLY_VERIFIED` | Gate B & Shared V5 (`2.0.0`) collective approval |
| **Open Collective Decisions (`DEC-14`, `DEC-15`, Shared V5)** | `DEC-14` (`Option B` artifact transfer) & `DEC-15` (evaluation tracking store isolation) formally `OPEN`; Shared V5 (`2.0.0`) pending | `PENDING_COLLECTIVE_APPROVAL` | Three-member signed disposition & identical-revision schema approval |
| **Application Integration (`Gate E+`)** | Proposed public-only approved model consumption (`FINAL_APPROVED` + `frozen_pair_digest`) | `PROPOSED_NOT_IMPLEMENTED` (`NOT_VERIFIED` locally) | Gate E final evaluation, `M2-A34`/app integration spec handoff |

---

## 2. Required Interface & Adapter Changes (`CF-01`–`CF-13`)

### 2.1 Shared V5 (`2.0.0`) Interface Alignment (`CF-11`)

1. Move from provisional `"1.0.0"` Judge contract models and `"1.0.0"` Shared V4 schemas (`shared/schemas.py`) to collectively approved **Shared V5 (`wire_schema_version = "2.0.0"`)** preserving `Registry 1.6.0` and `Handover 1.1.0` lineage compatibility.
2. Add approved artifact/lineage fields omitted in provisional `v1.0.0` (`F-A27-04`, `REM-13`): `artifact_role`, `artifact_size_bytes`, `production_lineage_eligible`, explicit version/producer/family dispatch (`REM-12`, zero fallback guessing), plus `ApprovalUsability`, canonical `completed_at_utc`, and `frozen_pair_digest` (`A17-F01` / `A08-F01`).
3. Bind `CandidateArtifactReference` version-aware URI rules (`F-A27-01` / Gate A Item 3): legacy M1 historical artifacts resolve strictly under `Alternative A` / read-only trusted root with `production_lineage_eligible=False`, never fabricated campaign IDs (`F-A27-02`).
4. Implement canonical digest preimage rules (`NV1`–`NV8`, `VG1`–`VG11`), separating `manifest_sha256 != split_manifest_id` and `effective_config_sha256 != canonical provenance_sha256` (`F-A27-03`).

### 2.2 Required Judge Production Adapters (`CF-13` — Bridging `judge_foundation/` to Step 2.6)

`judge_foundation/` intentionally isolates pure domain logic from live contracts. Eight adapter boundaries must be built in authorized **Judge Step 2.6**:
1. **Numeric & Metrics Evaluator Adapter:** Adapt `metrics.py` (`QUAL-01` aligned single-class AP & tolerance vs pinned `sklearn`/`numpy`) to `JudgeMetricsEnvelope` & `PrivateFinalEvaluationRecord`.
2. **`G14` Consistency Adapter:** Wire `verify_metric_consistency` into `GateResult` / `FinalGateResult` `G14_METRIC_CONSISTENCY`.
3. **`StructuredError` Mapper (`INACTIVE_ADAPTER_MAPPING_INVENTORY`):** Connect all `11` `JF_*` codes to Shared V5 `StructuredError` codes & `JudgeFeedbackCode`/`FinalGateFeedbackCode`.
4. **`DEC-14 Option B` Transfer & Resolver Adapter:** Connect `artifact_integrity.py` FD/lstat checks to signed manifest verification, trusted producer origin verification, immutable staging lock (`A17-Q06` / `GAP-03`), and explicit deserialization gating.
5. **`SB-01` / `SB-02` Durable Ledger & Contradiction Guard Adapter:** Replace `SyntheticLedger` with authoritative SQLite WAL validation/final allowance & projection stores implementing mandatory **Stage-1 `SB-01`** authorization + raw contradiction checks (`IMP-01`–`IMP-05`) across all `5` retrieval surfaces (`retrieve_public_final_result`, `get_approved_reference`, `inspect_status`, `replay`, `export`).
6. **Production Policy Evaluator Adapter:** Bind `FrozenChampion` / `FrozenBaseline` pair and gate rules (`G01`–`G14`, `F01`–`F08`) without `synthetic_only=True`.
7. **`SB-02` Public Projection & Privacy Adapter:** Map `privacy.py` allowlist controls onto `ReleasedValidationFeedback`, `JudgeFeedbackRetrievalResult`, and `PublicFinalEvaluationResult`.
8. **Gateway Port & `DEC-15` Isolated Tracking Adapter:** Own M3-exclusive `mlflow_run_id` inside `ckd-agent-loop-official-eval` (physical store isolation for `FINAL`), leaving M1's `25` legacy runs (`ckd-agent-loop-v2-dev` ID `308803300337269109`) completely untouched.

---

## 3. Proposed Staged Integration Sequence & Gate Prerequisites

1. **Pre-Gate B Partner Closures (Active Unblockers):**
   - Resolve `M3-A22` `BLK-R2-02` / `CP03` (either M3 Option A administrative waiver of M2 external CSV defects or 1-turn M2 patch) -> issue Controlled R2 Release to Member 1 -> activate and complete **`M1-A28`** (including `ml/integration/judge_adapter.py` AST & wire audit).
   - Remediate Standalone Agent V6 residual defects (`M3-A21`: `controller.py` SQL `attempts` bug, `registry.py::open_campaign_session` pre-Stage-12.1 fallback, and stage-scoped `test_tracking_foundation.py`).
   - Collectively sign & close **`DEC-14` (`Option B`)** and **`DEC-15`**.
2. **Gate B (`GATE_B_IMPLEMENTATION_AUTHORIZED` Required):**
   - Approve identical Shared V5 (`wire 2.0.0`) source/schema package across M1, M2, M3.
   - Implement Shared V5 and Judge Step 2.6 (`CF-01`–`CF-13`), run `NV1`–`NV8` / `VG1`–`VG11` golden vectors, `QUAL-01` `sklearn` parity, `QUAL-02` privileged symlink tests, and migrated `2,134`+ Judge contract tests.
   - Execute `ITEST-01`–`ITEST-18` (including `SB-01` cross-surface contradiction suite `ITEST-12`–`ITEST-18`, preserving accepted `ITEST-07`).
3. **Gate C (Synthetic Cross-Member Integration):** Verify end-to-end M1->M2->M3 synthetic campaign execution (`cross_member_agent_judge_integration_acceptance` moves from `WITHHELD` to `ACCEPTED`).
4. **Gate D (Official Validation & `GOV-06`):** Separately authorize `Alternative A` (or `Alternative B`) artifact handover feasibility, M1 artifact byte/SHA checks (`Q04`), and official development-loop validation.
5. **Gate E (Restricted Final Evaluation & `GOV-09`):** Single-use holdout allowance ledger execution, private/public `PublicFinalEvaluationResult` release, and **Application Integration Prerequisites** (verified `FINAL_APPROVED` public record, verified `frozen_pair_digest`, independent artifact hash match, and clinical validation disclosure outside M3-A23).

---

## 4. Machine-Readable Integration Dependency Matrix

| Requirement ID | Responsible Member | Current Status | Required Input | Proposed Implementation Location | Verification Requirement | Acceptance Authority | Blocking / Nonblocking |
|---|---|---|---|---|---|---|---|
| `DEP-INT-01` (`BLK-R2-02` / `CP03`) | Member 2 + Member 3 | `BLOCKED_PENDING_PREREQUISITE` (`Controlled R2 release: WITHHELD`) | Signed M3 waiver or M2 external CSV patch matching `M2_Agent_Request_Result_Interface_Handover_V4.zip` | External R2 evidence bundle & conditional release letter | Zero undisclosed internal workstation paths in 4-item M1 release bundle | Member 3 (Praveen Kumar) | `BLOCKING` (for R2 release & `M1-A28`) |
| `DEP-INT-02` (`M1-A28` & `ml/integration`) | Member 1 (+ M3 review) | `BLOCKED_PENDING_PREREQUISITE` (`M1-A28: INACTIVE`) | Released R2 bundle + `ml/integration/judge_adapter.py` actual source | `CKD-AGENT-LOOP` `ml/integration/` (`feature/1-ml-pipeline`) | Resolving `M1-SRC-MISSING-9-FIELDS`, `Q01` blank `semantic_meaning`, static M1-M2 parity | Member 1 + Member 3 | `BLOCKING` (for Gate B / Gate C) |
| `DEP-INT-03` (`Standalone V6` `WP02`) | Member 2 (+ M3 review) | `IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` (`M3-A21`: `C4..C7` not met) | Corrected `controller.py`, `registry.py`, `test_tracking_foundation.py` | Agent repository (`agent/orchestration/controller.py`, `agent/registry.py`, `tests/agent/`) | Full `82/82` clean pytest run + standalone E2E `audit_entry_count > 2` | Member 2 + Member 3 (`WP02` acceptance) | `BLOCKING` (for Gate C integration; non-blocking for Gate B spec) |
| `DEP-INT-04` (`DEC-14` `Option B`) | Member 1 + Member 2 + Member 3 | `PENDING_COLLECTIVE_APPROVAL` (`DEC-14: OPEN`) | Revised collective DEC-14 proposal + M2 standalone concurrence | `shared/` handover contract + Judge `DEC-14` receiving gate | Receiving-side byte/SHA-256 recomputation + canonical vs legacy resolver tests (`ITEST-01..06`) | Member 1 + Member 2 + Member 3 | `BLOCKING` (for artifact transfer & Gate D) |
| `DEP-INT-05` (`DEC-15` Tracking Isolation) | Member 1 + Member 2 + Member 3 | `PENDING_COLLECTIVE_APPROVAL` (`DEC-15: OPEN`) | Revised collective DEC-15 proposal + M1 12 conditions + M2 concurrence | Judge Step 2.6 tracking port + isolated eval MLflow store | ACL/store separation proof (`ckd-agent-loop-official-eval` != `v2-dev`); `25` legacy runs untouched | Member 1 + Member 2 + Member 3 | `BLOCKING` (for official Judge tracking) |
| `DEP-INT-06` (`Shared V5` `2.0.0` / `CF-11`) | Member 2 (owner) + M1 + M3 | `PENDING_COLLECTIVE_APPROVAL` (`Gate B: OPEN`) | Closed `M3-A12` Gate A 4-archive chain | `shared/schemas.py`, `shared/validators.py`, `shared/errors.py` | Wire schema `2.0.0` Pydantic validation, `NV1`–`NV8` / `VG1`–`VG11` golden vectors, `ITEST-01..08` | Member 1 + Member 2 + Member 3 | `BLOCKING` (for Gate B closure) |
| `DEP-INT-07` (`Judge Step 2.6` / `SB-01` / `SB-02` / `CF-01..13`) | Member 3 (+ M2 gateway) | `PROPOSED_NOT_IMPLEMENTED` | Approved Shared V5 `2.0.0` + Gate B authorization | Production Judge package (migrating `M3_Judge_Contract_Proposal_V2/` + `judge_foundation/` adapters) | Migrated `2,134`+ contracts + `ITEST-09..18` (`SB-01` Stage-1 guard, `IMP-01..05` replay/concurrency) | Member 3 (+ Member 1 / Member 2 confirmation) | `BLOCKING` (for Gate B & Gate C) |
| `DEP-INT-08` (`QUAL-01` & `QUAL-02` Platform Checks) | Member 3 | `SYNTHETICALLY_VERIFIED` (`QUAL-01` / `QUAL-02` open) | Approved Gate B CI venv (`numpy`, `scipy`, `sklearn`) + privileged symlink runner | Judge verification CI / Step 2.6 test suite | Zero skipped symlink tests (`QUAL-02`); exact single-class AP & tolerance diff verification (`QUAL-01`) | Member 3 | `NONBLOCKING` (for `M3-A23` doc prep); `BLOCKING` (for Gate B/C acceptance) |
| `DEP-INT-09` (`Gate D` Validation & `GOV-06`) | Member 1 + Member 2 + Member 3 | `BLOCKED_PENDING_PREREQUISITE` (`NOT_AUTHORIZED_DEFERRED`) | Closed Gate B & Gate C + `Alternative A` live feasibility & Item 12 origin evidence | Official validation runtime & Judge `VALIDATION` ledger | Verified M1 raw `.joblib` bytes (`Q04`), `GOV-06` disposition, official validation run | Member 1 + Member 2 + Member 3 (plus project governance) | `BLOCKING` (for Gate E) |
| `DEP-INT-10` (`Gate E` Final Eval, `GOV-09` & App Integration) | Member 3 (+ M1/M2/App) | `PROPOSED_NOT_IMPLEMENTED` (`NOT_VERIFIED` locally — missing `M2-A34`/app spec) | Closed Gate D + single-use holdout authorization + `GOV-09` + app spec | Restricted final evaluator, `PublicFinalEvaluationResult` store, downstream app client | `ITEST-15`, holdout budget single-use atomic test, `FINAL_APPROVED` startup hash gate, clinical caveat check | Three members + evaluation authority | `BLOCKING` (for final release & app deployment) |
