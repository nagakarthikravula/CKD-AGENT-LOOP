# M2-A34 Agent Integration Architecture & Synthetic Configuration Guide

- **Baseline:** Immutable Standalone Agent V6 (`2bfad04cb2fc54ec89e82f56238e7e6580e672e1f715cc4ebf9dc1e24fda5f23`).
- **Overlay Fix (`WP01`):** Fixed `controller.py::_emit_attempt_observations()` SQL from nonexistent `attempts` table (`attempt_number`, `state`) to real `execution_attempts JOIN logical_experiments` (`attempt`, `run_id`, `attempt_state`, `model_type`), and replaced silent `except Exception: pass` with explicit `self.observation_errors` recording.
- **Isolation Safeguard (`WP02`):** `SyntheticExecutionLock` enforces single-process exclusive workspace locking and rejects path escape.
- **Synthetic Doubles (`WP07`):** `SyntheticTrainerDouble` and `SyntheticJudgeDouble` (mock-only; zero unreleased M1/M3 imports).
- **Governance:** Gate A `CLOSED`; Gate B/`DEC-14`/`DEC-15` `OPEN`; predictive accounting discrepancy (`47/60` vs `106/106`) preserved for governance clarification; zero genuine fitting or release performed.
