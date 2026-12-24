# Member 1 Final Presentation Content

> Concise slide-ready outline. **Do NOT claim live cross-member integration, clinical validation, or production readiness.**

- **Slide 1 — CKD Research Problem:** Predicting 12-month ≥5% simulated eGFR decline (`simulated_decline_5pct_12m`) across longitudinal landmarks (`month 0, 6, 12`) requires strict leakage prevention, reproducibility, and governance.
- **Slide 2 — Proposed Solution:** A three-member **CKD Agent Loop** separating ML Pipeline (Member 1), Autonomous Agent & Shared Contracts (Member 2), and Independent Judge (Member 3).
- **Slide 3 — System Architecture:** Member 1 implemented & published on `feature/1-ml-pipeline` (`81ed3f3`); cross-member Shared V5 integration pending `M3-A15`, `M2-A31`/`M1-A28`, `DEC-14`, `DEC-15`, and Gate B.
- **Slide 4 — Team Contributions:**
  - *Member 1 (complete locally & published):* Dataset governance, grouped CV, preprocessing, 3 models, 2 baselines, strict metrics, accounting (`106/106 CLOSED`), `18` artifacts, MLflow (`22+3`), `ml/integration/` adapters, `17` docs.
  - *Member 2 (external):* Autonomous Agent & Shared Contract Owner (`feature/2-agent-loop`, controlled handover pending `M2-A31`/`M1-A28`).
  - *Member 3 (external):* Independent Judge Engineer (`M3-A14` provisional contracts statically reviewed in `M1-A27`; temporarily unavailable for `M3-A15`).
- **Slide 5 — Dataset & Methodology:** `21,000` rows, `7,000` patients, `37` predictors (`42` post-preprocessing features), patient-disjoint `v2-sgkf5-dev-1.0` 5-fold CV, train-only preprocessing.
- **Slide 6 — Model Performance *(historical reported dev pooled OOF)*:** Dummy prior `0.499798` | eGFR-only LR `0.752082` | LR `0.791253` | RF `0.799827` | XGBoost **`0.821626`** (AUPRC `0.582802`, Brier `0.155572`). No champion selected.
- **Slide 7 — Autonomous Agent Responsibilities:** Propose validated experiment requests, respect closed predictive budget (`0` retries), ingest genuine-only results, route candidates to Judge via shared contracts.
- **Slide 8 — Independent Judge Responsibilities:** Own official validation (`validation.csv`) & restricted final evaluation, verify artifact manifests/digests/provenance, issue independent verdicts & separate tracking (`DEC-15`).
- **Slide 9 — Governance & Safety Controls:** `106/106 CLOSED` ledger, execution-owned HMAC signing, `10/10` positive controls, `8/8` fail-closed runner checks, `21` sanitized error codes, hardened `.gitignore`, `18/18` `PortableId` & SHA-256 verified artifacts.
- **Slide 10 — Demonstration Workflow:** Read-only walkthrough of published code, metrics, artifacts metadata, MLflow counts, and safe `--phase13-focused` check — followed by proposed (inactive) Agent–ML–Judge flow.
- **Slide 11 — Current Status:** Member 1 independent engineering **`100%` complete** (`MEMBER1_LOCAL_IMPLEMENTATION_COMPLETE`, published `81ed3f3`); collective integration **`PENDING`**.
- **Slide 12 — Research Limitations:** Simulated target, non-chronological CV, `M8-64` aggregate-only reproduction, uncalibrated probabilities, no champion, not clinically validated, not production-ready.
