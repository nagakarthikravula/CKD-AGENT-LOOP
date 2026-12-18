# Remaining Implementation Roadmap (Phases 8–16 — Not Started)

Completed milestones (strictly under `ExecutionMode.MOCK`):
- **Phases 0–2**: Environment, dependency smoke checks, V4 shared ML-facing contracts (`schema_version = 1.0.0`).
- **Phases 3–5 + Hardening (`M2-P5-001..003`)**: Typed Agent configuration, mock vertical slice, SQLite WAL persistent campaign registry (`schema_version = 1.1.0`), conservative retry/tracking-uncertainty policy, and crash recovery.
- **Phase 6**: Active V4 search space mapping (`agent/search_space.py`), `ExperimentPlanner`, and typed internal Python tool layer (`AgentInternalTools`).
- **Phase 7**: Persistent campaign-bound `TPESampler(seed=42, n_startup_trials=5)` Optuna study manager, 1-to-1 trial bindings, strict `cv_metrics.auroc` objective extraction, Mock Judge isolation, crash reconciliation, permanent optimization closure, and bounded CLI driver.

Out of scope / Not Started (Phases 8–16):
- **Phases 8–9**: Autonomous feedback processing loop and multi-step orchestration controller coordinating optimization closure with empirical evaluation requests.
- **Phases 10–12**: Champion selection rules, champion freeze orchestration, final evaluation authorization workflow, and isolated MLflow parent/child audit logging.
- **Phases 13–16**: Member 1 production `TrainerPort` (`TrainingRuntimeContext`, actual V2 data & estimator factory), Member 3 authoritative `JudgePort` contracts (`M3-M2-006` / `M2-M3-F001..F008` reconciliation), three-member end-to-end verification, and production handover.
