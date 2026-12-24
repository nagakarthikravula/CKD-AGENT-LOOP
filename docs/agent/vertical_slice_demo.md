# Phase 4 Executable Vertical Slice Demonstration (`scripts/run_mock_agent.py`)

## CLI Commands (Run from Repository Root)

```bash
python -m scripts.run_mock_agent --config configs/agent_config.yaml --model logistic_regression --scenario pass
python -m scripts.run_mock_agent --config configs/agent_config.yaml --model random_forest --scenario fail
python -m scripts.run_mock_agent --config configs/agent_config.yaml --model xgboost --scenario inconclusive
python -m scripts.run_mock_agent --config configs/agent_config.yaml --model dummy_prior --scenario pass
python -m scripts.run_mock_agent --config configs/agent_config.yaml --model logistic_regression --scenario trainer_failure
python -m scripts.run_mock_agent --config configs/agent_config.yaml --model logistic_regression --scenario undefined_auroc
```

## Exit Code Semantics

- **`0` (Demonstration Completed Cleanly)**: Returned when the Agent controller completes the configured synthetic demonstration — including `mock_verdict = PASS`, `FAIL`, `INCONCLUSIVE`, controlled `trainer_failure` (`judge_invocation_count = 0`), and `undefined_auroc` (`objective_value = null`). A mock Judge `FAIL` represents the expected domain outcome of that scenario, **not** a broken CLI process.
- **`1` (Technical / Policy Failure)**: Returned on missing/invalid YAML config (`AGENT_CONFIGURATION_ERROR`), `execution_mode="production"` (`UNSUPPORTED_PRODUCTION_MODE`), rejected invalid/out-of-policy request, malformed Trainer/Judge response, or unexpected CLI exception.
