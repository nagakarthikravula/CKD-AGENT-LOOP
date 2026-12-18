# Execution Mode Isolation & Safeguards

1. **Explicit Modes (`ExecutionMode`)**: `"mock"` and `"production"`. Invalid mode names fail configuration parsing (`AgentConfigurationError`).
2. **Fail-Closed Production Rejection**: Whenever `config.project.execution_mode == ExecutionMode.PRODUCTION`, `ensure_execution_mode_supported()` raises `ProductionModeUnsupportedError` in `AgentController.__init__`, `AgentController.run_single_candidate()`, and `scripts/run_mock_agent.py` **before** calling any Trainer, MockJudge, artifact API, dataset loader, or final evaluation path.
3. **No Silent Mock Fallback**: Supplying `MockTrainer` / `MockJudge` alongside `execution_mode="production"` is still rejected cleanly (`ProductionModeUnsupportedError`).
4. **No Final Evaluation**: Config forbids `judge.final_evaluation_enabled: true`; `reject_production_final_evaluation` raises `ProductionModeUnsupportedError`; `MockJudgeRequest`, `MockJudgeFeedback`, and `MockExecutionResult` hard-code `final_evaluation_performed=False` and `production_approved=False`.
5. **Import Isolation**: Subprocess import inspection confirms mock execution never imports `sklearn`, `xgboost`, `joblib`, `ml`, `mlflow`, or `optuna`. (Process-level tests verify import hygiene; full OS-level container/permission isolation remains a runtime deployment control.)
