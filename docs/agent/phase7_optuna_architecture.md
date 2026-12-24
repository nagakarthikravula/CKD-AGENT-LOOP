# Phase 7 Optuna Ask-and-Tell Architecture (`agent/optimization/`)

## 1. Components
- `agent/optimization/study_manager.py`: `OptunaStudyManager`, `make_study_name()`.
- `agent/optimization/trial_models.py`: `TrialLifecycleState`, `OptunaStudyRecord`, `OptunaTrialBindingRecord`, `ObjectiveExtractionResult`, `OptimizationStepResult`, `OptimizationRunSummary`, `OptimizationReconciliationReport`.
- `agent/optimization/trial_registry.py`: `OptunaTrialRegistry`.
- `agent/optimization/reconciliation.py`: `extract_valid_oof_auroc()`, `reconcile_campaign_and_study()`.
- `agent/optimization/optimizer.py`: `MockOptimizationDriver`.
- `scripts/run_mock_optimization.py`: Bounded optimization CLI.

## 2. Optuna Configuration
- **Sampler**: `optuna.samplers.TPESampler(seed=42, n_startup_trials=5)` (`AgentConfig.optimization`).
- **Direction**: `MAXIMIZE` (`StudyDirection.MAXIMIZE`).
- **Objective**: `CandidateResult.cv_metrics.auroc` (pooled development OOF AUROC only).
- **Execution Mode**: Sequential ask-and-tell (`study.ask()` -> validate/bind -> `PersistentAgentController.execute(..., skip_mock_judge=True)` -> validate objective -> `study.tell(...)`). No `study.optimize()` loop and no Optuna pruning.

## 3. Judge Feedback Isolation (M3-M2-006 Constraints)
- `MockOptimizationDriver` invokes `PersistentAgentController.execute(req, skip_mock_judge=True)`, so empirical Mock Judge evaluation does not execute during optimization (`judge_invocation_count == 0`).
- Objective extraction, proposal generation, and trial ordering never inspect Mock Judge verdicts, `validation_metrics`, or restricted metrics.
- Phase 4–5 single-candidate tests continue calling `skip_mock_judge=False` by default.
