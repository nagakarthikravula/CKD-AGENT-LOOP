# Member 3 Non-Blocking Boundary & Pending Requirements (`Stage O` / `D11`)

Per user authorization (`M1-M2-015` / `M1-M2-016`), Member 2 Phase 2.7 ML-facing contracts proceed without blocking on Member 3. Authoritative Judge contracts are **not** included in `shared/schemas.py`.

---

## 1. Future Replaceable `JudgePort` Architecture

When Phase 3 orchestration introduces Judge integration, the Agent controller will depend strictly on an abstract `JudgePort` protocol isolated behind an adapter layer (`agent/ports/judge_port.py`):

- **Production Adapter (Future Member 3 Integration)**:
  - Calls Member 3's authoritative verification/Judge interface.
  - Strictly validates authoritative Member 3 response contracts (`JudgeFeedback`, `JudgeVerdict`) once approved by Members 1, 2, and 3.
- **Mock Development Adapter (Explicit Dev-Only Mode)**:
  - Activated **only** by explicit development flag/configuration (e.g., `--judge-mode=mock-dev` in isolated local testing).
  - Kept strictly isolated from `shared/` production contracts.
  - **Forbidden**: Production orchestration must **never** silently fall back to a mock Judge when the real Judge is unavailable or unconfigured (`fail closed`).
  - **Forbidden**: Mock Judge approvals must be tagged synthetic/mock and must **never** be represented or logged as real independent clinical or model approval.

---

## 2. Pending Member 3 Contracts & Policies

The following items remain exclusively owned by **Member 3 (Independent Judge Engineer)** and require three-member sign-off before Phase 4/Judge integration:

1. **Authoritative Contracts**: `JudgeRequest`, `JudgeFeedback`, `JudgeVerdict` (`PASS`, `FAIL`, `INCONCLUSIVE`), and `validate_candidate_judge_binding`.
2. **Validation Acceptance Thresholds**: Minimum AUROC, AUPRC, recall/specificity floors, and Brier score / ECE calibration acceptance gates.
3. **Champion Eligibility & Dummy Baseline Policy**: Formal enforcement that `dummy_prior` and `FAILED` candidates are permanently ineligible for champion promotion.
4. **Validation Checkpoint Policy (`validation.csv`)**: Governing when `allow_validation_holdout_scoring` is authorized and validation query budget limits.
5. **Restricted Final Evaluation Isolation**: Physical/permission access barriers keeping restricted test data completely inaccessible to Member 2 code and Agents.
6. **Trusted Verification Before Deserialization**: Independent SHA-256 verification of `pipeline.joblib` and `provenance.json` plus origin checks prior to Judge deserialization.
