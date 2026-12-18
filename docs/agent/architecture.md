# CKD Agent Loop — Phase 3–4 Agent Architecture

## 1. Scope & Non-Claims

This milestone implements **Phase 3 (Typed Agent Configuration & Architecture)** and **Phase 4 (Mock-First Single-Candidate Vertical Slice)** using deterministic synthetic data.

- **Included**: `agent/` package, typed YAML loader (`AgentConfig`), fail-closed `ExecutionMode` checks, `TrainerPort`, `MockJudgePort`, provisional mock Judge contracts (`agent/mock_contracts.py`), deterministic `MockTrainer` & `MockJudge`, `AgentController.run_single_candidate()`, and `scripts/run_mock_agent.py`.
- **Excluded (Phases 5–16)**: Persistent registry/casefold uniqueness enforcement, durable retry reservation, Optuna optimization loop, multi-candidate controller, champion selection, production Trainer/Judge adapters, MLflow logging, and restricted final evaluation.
- **Clinical Disclaimer**: The CKD prediction target is simulated; synthetic mock runs do **not** establish clinical validity or production readiness.

---

## 2. Package Layout

```text
agent/
  __init__.py          # Public exports
  config.py            # AgentConfig, ExecutionMode, load_agent_config, ensure_execution_mode_supported
  errors.py            # AgentError, AgentConfigurationError, ProductionModeUnsupportedError, MockExecutionError
  interfaces.py        # TrainerPort, MockJudgePort, reject_production_final_evaluation
  mock_contracts.py    # MockJudgeRequest, MockJudgeFeedback, MockExecutionResult, ExecutionEvent
  controller.py        # AgentController (single-candidate workflow)
  adapters/            # Reserved for future Member 1 & Member 3 adapters (empty in Phase 3-4)
  mocks/
    trainer.py         # MockTrainer, build_synthetic_experiment_request
    judge.py           # MockJudge
```

---

## 3. Control Flow (`AgentController.run_single_candidate`)

1. Fail-closed execution mode verification (`ensure_execution_mode_supported`) before touching any dependency.
2. Revalidate `ExperimentRequest` (`shared.schemas.revalidate_experiment_request`) and check compatibility with loaded `AgentConfig`.
3. Validate `request.attempt <= config.execution_budget.max_attempts_per_logical_experiment` (`<= 2`) and validate active search policy (`validate_initial_agent_search_parameters(..., require_complete=True)`).
4. Invoke injected `TrainerPort.train_candidate(request)` at most once.
5. Revalidate returned `CandidateResult` and bind identity/lineage (`validate_request_result_binding`).
6. If `status == FAILED`, stop cleanly (`TRAINER_FAILED`) and **never invoke the Judge**.
7. If `status == SUCCESS`, retrieve mock synthetic provenance (`MockProvenanceProvider`), enforce `validate_production_candidate_acceptance` against configured runtime policy (`runtime_n_jobs`), build `MockJudgeRequest`, and invoke `MockJudgePort.evaluate_candidate(judge_req)` at most once.
8. Validate `MockJudgeFeedback` identity and mock safeguard flags (`execution_mode == "mock"`, `synthetic is True`, `independent_production_approval is False`, `final_evaluation_performed is False`), returning `MockExecutionResult`.
