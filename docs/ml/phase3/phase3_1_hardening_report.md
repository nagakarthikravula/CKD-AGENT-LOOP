# Phase 3.1 Independent Configuration Hardening Report

> **Scope**: Targeted Phase 3.1 remediation (`M1-A06`) addressing the five findings (`M1-P3-002` through `M1-P3-006`) reproduced during independent review of `M1_Phase3_Review_V1.zip`. Preserves Phase 3 architecture, lockfiles, dependencies, and all 37 Phase 1/2 protected files.

---

## 1. Remediated Findings Summary

| Finding ID | Severity | Summary | Corrected Source | New Regression Test(s) | Final Disposition |
|---|---|---|---|---|---|
| `M1-P3-002` | HIGH | `artifacts.layout_template` allowed `../` traversal and extra path syntax | `ml/config/schemas.py` (`_validate_exact_artifact_layout_template`) | `tests/test_phase3_1_hardening.py::test_m1_p3_002_*` (11 cases) | `VERIFIED_CORRECTED` (config template layer; runtime IDs deferred to Phase 8/10) |
| `M1-P3-003` | HIGH | `artifacts.local_root` allowed `data/datasets` and protected project dirs | `ml/config/path_policy.py` (`resolve_artifact_root_path`), `ml/config/schemas.py`, `ml/config/loader.py` | `tests/test_phase3_1_hardening.py::test_m1_p3_003_*` (24 cases) | `VERIFIED_CORRECTED` (config boundary; atomic publication security deferred to Phase 10) |
| `M1-P3-004` | HIGH | `active_domain` allowed missing/empty or mutated model search domains | `ml/config/schemas.py` (`_validate_exact_model_family_specs`, `_EXPECTED_ACTIVE_SPECS`) | `tests/test_phase3_1_hardening.py::test_m1_p3_004_*` | `VERIFIED_CORRECTED` (`M1-P2D-003` & `M1-P3-001` contract conflicts retained for Phase 6/8) |
| `M1-P3-005` | MEDIUM | `fixed_parameters` allowed unknown kwargs and bool/float equality bypasses | `ml/config/schemas.py` (`_EXPECTED_FIXED_SPECS`, `_EXPECTED_RUNTIME_SPECS`) | `tests/test_phase3_1_hardening.py::test_m1_p3_005_*` | `VERIFIED_CORRECTED` |
| `M1-P3-006` | MEDIUM | Deeply nested flow YAML (`"x: " + "["*1500 + "0" + "]"*1500`) caused `RecursionError` in `yaml.compose()` | `ml/config/loader.py` (`_inspect_yaml_events_and_structure`) | `tests/test_phase3_1_hardening.py::test_m1_p3_006_*` | `VERIFIED_CORRECTED` |

---

## 2. Preserved Baselines & Non-Authorizations

- **Dependencies & Lockfiles**: Preserved `requirements.in`, `requirements-dev.in`, `requirements-lock.txt`, and `requirements-dev-lock.txt` unchanged; `M1-P3-001` (`scikit-learn==1.9.1` `LogisticRegression(penalty=...)` deprecation) retained for Phase 6.
- **Protected Source**: All 37 pre-Phase-3 protected files (`tests/test_phase1_inspection.py`, `tests/test_phase2_contracts.py`, `ml/contracts_proposal.py`, `ml/__init__.py`, etc.) remain byte-identical.
- **Unchanged Gates**: Phase 4, model training, official validation, restricted evaluation, Shared V5, Gate A, Gate B, and Git publication remain unauthorized.
