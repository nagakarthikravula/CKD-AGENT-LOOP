"""Stage I7: PersistentAgentController end-to-end invariant & failure-isolation tests."""

from __future__ import annotations

import yaml
import pytest

from agent.config import load_agent_config
from agent.controller import AgentController
from agent.errors import PersistenceError
from agent.mock_contracts import (
    MockJudgeVerdict,
    MockScenario,
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    SyntheticRuntimeFacts,
)
from agent.mocks.judge import MockJudge
from agent.mocks.trainer import MockTrainer, build_synthetic_experiment_request
from agent.persistent_controller import PersistentAgentController
from agent.registry import CampaignRegistry
from agent.registry_models import CampaignState
from agent.storage.sqlite_registry import SqliteCampaignRegistry


def test_persistent_controller_trainer_after_reservation_and_persisted_revalidation(
    tmp_path, valid_agent_config
):
    db = tmp_path / "pctrl.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-pc-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    events_seen = []

    class _OrderSpyTrainer:
        def __init__(self) -> None:
            self._inner = MockTrainer(scenario=MockScenario.PASS)

        def train_candidate(self, req):
            # Must already be RUNNING in SQLite BEFORE Trainer is called!
            unresolved = reg.list_unresolved_attempts("camp-pc-01")
            assert len(unresolved) == 1
            assert unresolved[0].attempt_state.value == "RUNNING"
            events_seen.append("TRAINER_SAW_RUNNING_RESERVATION")
            return self._inner.train_candidate(req)

        def get_last_provenance(self, req):
            return self._inner.get_last_provenance(req)

    ctrl = AgentController(valid_agent_config, _OrderSpyTrainer(), MockJudge(scenario=MockScenario.PASS))
    pctrl = PersistentAgentController(valid_agent_config, reg, ctrl)

    req = build_synthetic_experiment_request(
        campaign_id="camp-pc-01",
        run_id="run-01",
        experiment_id="exp-pc-01",
    )
    out = pctrl.execute(req)
    assert events_seen == ["TRAINER_SAW_RUNNING_RESERVATION"]
    assert out.execution_status.value == "SYNTHETIC_EVALUATION_COMPLETED"
    assert out.mock_judge_verdict == MockJudgeVerdict.PASS
    assert out.production_approved is False
    assert out.final_evaluation_performed is False
    assert out.reservation_id is not None

    reloaded = reg.load_persisted_outcome(out.reservation_id)
    assert reloaded is not None
    assert reloaded.campaign_id == "camp-pc-01"


def test_persistent_controller_invalid_request_and_persistence_failure_blocks_safely(
    tmp_path, default_config_path, valid_agent_config
):
    db = tmp_path / "pctrl_err.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-pce-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )

    trainer_calls = {"count": 0}

    class _SpyMockTrainer:
        def __init__(self) -> None:
            self._inner = MockTrainer(scenario=MockScenario.PASS)

        def train_candidate(self, req):
            trainer_calls["count"] += 1
            return self._inner.train_candidate(req)

        def get_last_provenance(self, req):
            return self._inner.get_last_provenance(req)

    ctrl = AgentController(valid_agent_config, _SpyMockTrainer(), MockJudge())
    pctrl = PersistentAgentController(valid_agent_config, reg, ctrl)

    # 1. Invalid / malformed request never allocates reservation or invokes Trainer
    bad_req = build_synthetic_experiment_request(
        campaign_id="camp-pce-01",
        run_id="run-01",
        experiment_id="exp-pce-01",
    ).model_copy(update={"campaign_id": "bad id spaces"})
    bad_out = pctrl.execute(bad_req)
    assert bad_out.execution_status.value == "INVALID_REQUEST"
    assert bad_out.trainer_invocation_count == 0
    assert trainer_calls["count"] == 0
    assert reg.get_budget_snapshot("camp-pce-01").total_reservations_used == 0

    # 2. Simulated result persistence failure AFTER Trainer executes -> marks RECONCILIATION_REQUIRED
    orig_record = reg.record_execution_outcome

    def _boom_record(*args, **kwargs):
        raise PersistenceError("Simulated commit failure after Trainer call")

    reg.record_execution_outcome = _boom_record  # type: ignore[method-assign]
    req_ok = build_synthetic_experiment_request(
        campaign_id="camp-pce-01",
        run_id="run-01",
        experiment_id="exp-pce-01",
    )
    out_fail_persist = pctrl.execute(req_ok)
    assert out_fail_persist.execution_status == "PERSISTENCE_FAILED"
    assert out_fail_persist.reconciliation_required is True
    assert trainer_calls["count"] == 1  # Executed once, NOT automatically repeated!
    assert reg.get_campaign("camp-pce-01").campaign_state == CampaignState.BLOCKED_RECONCILIATION

    # Restore method and confirm further execution blocked until reconciliation
    reg.record_execution_outcome = orig_record  # type: ignore[method-assign]
    next_req = build_synthetic_experiment_request(
        campaign_id="camp-pce-01",
        run_id="run-01",
        experiment_id="exp-pce-02",
        hyperparameters={"C": 2.0, "penalty": "l2", "class_weight": None},
    )
    blocked = pctrl.execute(next_req)
    assert blocked.execution_status == "BUDGET_REJECTED"
    assert blocked.reconciliation_required is True
    assert trainer_calls["count"] == 1  # Trainer never called again!

    # 3. Production mode rejected cleanly
    raw = yaml.safe_load(default_config_path.read_text(encoding="utf-8"))
    raw["project"]["execution_mode"] = "production"
    prod_path = tmp_path / "prod.yaml"
    prod_path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    prod_cfg = load_agent_config(prod_path)
    pctrl.config = prod_cfg
    out_prod = pctrl.execute(next_req)
    assert out_prod.execution_status.value == "UNSUPPORTED_PRODUCTION_MODE"
    assert trainer_calls["count"] == 1
