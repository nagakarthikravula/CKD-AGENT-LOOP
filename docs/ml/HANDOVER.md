# Consolidated Member 1 Technical Handover (Phase 12)

> **Phase 12 Disposition:** `PHASE12_LOCAL_TESTING_DOCUMENTATION_COMPLETE_SHARED_DEPENDENCIES_PENDING`
> **Live Cross-Member Integration:** `LIVE_CROSS_MEMBER_INTEGRATION_NOT_AUTHORIZED_NOT_EXECUTED`
> **Phase 13 GitHub Publication:** `PHASE13_GITHUB_PUBLICATION_NOT_AUTHORIZED_NOT_EXECUTED`

This document consolidates the Member 1 ML Pipeline handover for **Member 2 (Agent)** and **Member 3 (Judge)** as of Phase 12 (`M1-A24`). Detailed standalone handover documents and Phase 11 proposals are preserved under `E:\CKD_Contract_Review\M1_Phase11_Integration\` and `E:\CKD_Contract_Review\M1_Phase12_Testing_Documentation\`.

## 1. Member 2 (Agent) Summary
- **Entry points:** `ml/integration/training_adapter.py` (`prepare_training_request`, `submit_training_request`) and `ml/integration/result_adapter.py` (`project_genuine_training_result`, `project_historical_phase10_reference`).
- **Allowed model families:** `logistic_regression`, `random_forest`, `xgboost`. Baselines (`dummy_prior`, `egfr_only_logistic_regression`) are permanently rejected with `BASELINE_CANDIDATE_PROHIBITED`.
- **Current execution status:** Calling `submit_training_request` fails closed with `AUTHORIZATION_CLOSED` / `PREDICTIVE_BUDGET_EXHAUSTED` because the genuine ledger is closed at `106 / 106`. Zero automatic retries (`auto_retry_allowed = False`).
- **Historical reference results:** Full-precision pooled metrics for all 5 models are documented in [METRICS_REFERENCE.md](METRICS_REFERENCE.md) (XGBoost highest AUROC `0.821626` / AUPRC `0.582802` / Brier `0.155572`).

## 2. Member 3 (Judge) Summary
- **Entry point:** `ml/integration/judge_adapter.py::build_judge_handover_package` returning `JudgeHandoverPackage` (schema version `JUDGE_HANDOVER_SCHEMA_VERSION`).
- **Artifact & lineage integrity:** `18/18` Phase 10 artifacts (`15` CV + `3` full-dev, all `production_lineage_eligible: false`) cross-verify against local MLflow (`ckd-agent-loop-v2-dev`, ID `308803300337269109`, `22` `FINISHED` + `3` preserved historical `FAILED` runs) and the `106/106` closed ledger.
- **Preserved qualifications:**
  - `M8-64`: `M8_64_AGGREGATE_REPRODUCTION_VERIFIED_PREDICTION_LEVEL_UNAVAILABLE`
  - Simulated outcome semantics (`simulated_decline_5pct_12m`); no clinical validation
  - Uncalibrated probabilities; no threshold optimization; no champion selection
  - No live Shared V4 / Registry 1.6.0 / Gate A/B / Package B / Shared V5 integration

## 3. Open Cross-Member Decisions

| Decision | Topic | Status | Impact |
|---|---|---|---|
| `DEC-14` | Artifact reference format, URI scheme, and ownership | `OPEN` | Required before live Member 2/3 artifact exchange |
| `DEC-15` | MLflow lineage contract and tracking URI ownership | `OPEN` | Required before live cross-member tracking integration |
| Shared V4 / Registry 1.6.0 | Canonical shared schema & contract approval | External / Pending | `ml/contracts_proposal.py` (`2.0.0`) remains `PROPOSAL_ONLY_NOT_TEAM_APPROVED` |

## 4. Inactive Phase 13 Reference

GitHub publication (`git add`, `commit`, `push`, `tag`, PR) is **NOT authorized** in Phase 12. See `E:\CKD_Contract_Review\M1_Phase12_Testing_Documentation\Inactive_Phase13_GitHub_Publication_Plan.md` (`INACTIVE_PROPOSAL_NOT_AUTHORIZED`) for the future checklist, including explicit exclusion of `runtime/phase8/` and untracked root `development.yaml`.
