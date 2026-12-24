# Phase 10 Acceptance Findings Summary (`M2-P10-001` through `M2-P10-004`)

- **Review Baseline**: `M2_Agent_Phase10_V1.zip` (`566,674` bytes, SHA-256 `8bfa9d519c102bc4ce657cda6274c88cc5a84eb3e85dbbdc8e3e913cb354fff3`)
- **Remediation Target**: `M2_Agent_Phase10_V2` (`registry schema v1.4.0`, `shared/schemas.py` unchanged `schema_version = 1.0.0`)
- **Pre-Remediation Backup**: `C:\Projects\CKD_CONTRACT_REVIEW\M2_Pre_Phase10_Remediation_Backup_V1.zip`

## Disposition Summary

| Finding | Severity | Reproduced on V1 | Corrected in V2 | Regression Evidence | Disposition |
|---|---|---|---|---|---|
| **M2-P10-001** | HIGH | Yes (`feedback_ingested_without_plan=True`, post-hoc subset accepted) | Yes (mandatory `ExpectedEvaluationPlan` in SQLite v1.4.0 prior to feedback/closure) | `tests/agent/test_phase10_remediation_plan.py` | **RESOLVED AND VERIFIED** |
| **M2-P10-002** | HIGH | Yes (Worker A committed `CHAMPION_SELECTED` after Worker B set `blocked_integrity=1`) | Yes (`persist_selection_decision_idempotently` re-verifies campaign/attempts/plan/evidence/feedback inside `BEGIN IMMEDIATE`) | `tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_002_*` | **RESOLVED AND VERIFIED** |
| **M2-P10-003** | MEDIUM | Yes (`evaluation_protocol_version` mutation classified as identical replay) | Yes (`ImmutableFreezeIntent` canonical intent covers all scientific/lineage/policy/security fields) | `tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_003_*` | **RESOLVED AND VERIFIED** |
| **M2-P10-004** | MEDIUM | Yes (conflicting `selection_digest` raised without persisting `blocked_integrity=1` or event) | Yes (`_record_integrity_block_in_tx` commits durable campaign block & event before raising after tx commit) | `tests/agent/test_phase10_remediation_selection_freeze.py::test_p10_004_*` | **RESOLVED AND VERIFIED** |

## Preserved Existing Cross-Team Findings (Unmodified Scope)

The following external/cross-team items remain tracked outside this Phase 10 V2 remediation:
- `M3-V4-001`, `M3-V4-002`, `M3-V4-003`, `M3-V4-005`, `M3-V4-006`
- `M3-V3-011`, `M3-V3-018`
- `M2-V4-AUTH-001`, `M2-V4-AUTH-002`
- `AUDIT-006` (production Windows case-insensitive artifact storage collision protection)
- `shared/schemas.py` remains untouched (`96,888` bytes, SHA-256 `6f63dd3eef4cd694f79614033c842f427f22dd2555275482ce37602468c99`).
