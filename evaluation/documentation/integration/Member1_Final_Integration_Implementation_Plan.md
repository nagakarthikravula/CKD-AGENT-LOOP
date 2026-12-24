# Member 1 Final Integration Implementation Plan *(INACTIVE)*

> **STATUS:** `INACTIVE_PLAN_IMPLEMENTATION_NOT_AUTHORIZED`
> **Basis:** `M1-A27` static compatibility findings (`F-A27-01`–`F-A27-08`, `REM-01`–`REM-14`). Actual Member 2 Agent compatibility findings are **pending `M1-A28`**. Do **not** edit source under this plan until applicable authorizations arrive.

## 1. Consolidated ML-Side Integration Requirements

| Area | Anticipated Requirement | M1-A27 Ref | Trigger / Gate |
|---|---|---|---|
| **Shared V5 request validation** | Align `ml/integration/schemas.py` wire schema version (`m1-judge-handover-local-v1` / provisional `2.0.0`) to approved Shared V5 `2.0.0` once published | `REM-12` | Shared V5 + Gate B |
| **Candidate result projection** | Keep genuine execution-owned results distinct from historical aggregates (`HISTORICAL_REFERENCE_CLASSIFICATION`), synthetic fixtures, and excluded baselines | `M1-A26` `I11`–`I16` | `M1-A28` + Shared V5 |
| **Artifact identity & URI correspondence** | Retain `18/18` `PortableId`-compliant `artifact_id`s & lowercase `Sha256Hex` digests; introduce version-aware URI rule separating opaque historical refs from future `<campaign>/<experiment>/attempt_<NNN>/pipeline.joblib` URIs | `REM-01`–`REM-03`, `F-A27-01` | `DEC-14` + Shared V5 |
| **Dataset, split & config provenance** | Never equate `manifest_sha256` with `split_manifest_id` or `effective_config_sha256` with `provenance_sha256`; emit separate agreed preimages under Shared V5 | `REM-04`–`REM-06`, `F-A27-03` | Gate A preimage + Shared V5 |
| **Campaign & execution identity** | Accept `(campaign_id, experiment_id, run_id, attempt)` from future authorized M2 campaigns; **never** fabricate lineage on historical M1 Phase 10 artifacts | `REM-09`, `F-A27-02` | `M1-A28` + Shared V5 |
| **DEC-14 artifact-transfer** | Support Option B portable manifest (`artifact_role`, `artifact_size_bytes`, `artifact_sha256`, `manifest_sha256`, dependency versions, `production_lineage_eligible: false`) with separately authorized receiving-side recomputation & deserialization | `REM-13`, `F-A27-04` | `DEC-14` collective approval |
| **DEC-15 tracking ownership** | Preserve all `25` runs (`22 FINISHED + 3 FAILED`) in `ckd-agent-loop-v2-dev` unchanged; Judge evaluation runs live exclusively in M3-owned tracking (`FINAL` store ACL/isolation open) | `REM-08`, `F-A27-05` | `DEC-15` collective approval |
| **Approved Judge metadata** | Keep `reservation_id` strictly distinct from Judge `authorization_id` (`SB-01`) and `eligible_for_official_evaluation` strictly Judge-owned | `REM-07`, `REM-10`, `REM-11` | `M3-A15` + Gate B |
| **Historical contract compatibility** | Preserve backward-readable handling for `Shared V4` / `Registry 1.6.0` metadata and `m1-metrics-v1` semantics (`precision=None` on undefined, AP not trapz) | `CM-05`, `REM-14` | Shared V5 + `M1-A28` |
| **Error handling & fail-closed** | Map `21` `IntegrationErrorCode` values (`auto_retry_allowed = False`) to shared error envelope without leaking paths/secrets or conflating M1 errors with Judge verdicts | `M1-A27` error matrix | `M1-A28` + Shared V5 |
| **Existing state preservation** | Zero mutation to `18` existing artifacts, `25` historical MLflow runs, or `106/106 CLOSED` ledger; any future genuine training requires separate explicit budget authorization | Hard rule | Always |

## 2. Out-of-Scope / Pending `M1-A28`
- Actual Member 2 `ExperimentRequest` / `CandidateResult` / `shared/schemas.py` field-level static comparison is **NOT** included here — explicitly deferred to separately authorized **`M1-A28`** after `M2-A31` controlled source release.
- Official validation, restricted final evaluation, calibration fitting, threshold tuning, and champion selection remain strictly out of scope.
