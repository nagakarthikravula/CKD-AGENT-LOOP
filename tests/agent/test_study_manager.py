"""Phase 7 OptunaStudyManager persistence, startup coverage, and fail-closed verification."""

from __future__ import annotations

import optuna
from optuna.study import StudyDirection
import pytest

from agent.config import ExecutionMode
from agent.errors import (
    CampaignConfigurationMismatchError,
    PersistenceError,
    ProductionModeUnsupportedError,
)
from agent.mock_contracts import SYNTHETIC_DATASET_SHA256, SYNTHETIC_SPLIT_MANIFEST_SHA256
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry


def test_study_creation_startup_enqueued_once_and_reopen(tmp_path, valid_agent_config):
    reg_db = tmp_path / "campaigns.sqlite3"
    study_db = tmp_path / "optuna.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-study-01",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg = OptunaTrialRegistry(reg)
    sm = OptunaStudyManager(valid_agent_config, study_db, treg)

    study, srec = sm.ensure_study_initialized("camp-study-01")
    assert study.direction == StudyDirection.MAXIMIZE
    assert isinstance(study.sampler, optuna.samplers.TPESampler)
    assert srec.sampler_seed == 42
    assert srec.startup_trials == 5
    assert srec.startup_enqueued is True

    # Verify exactly 3 startup trials queued across optimized families
    enqueued_families = []
    for _ in range(3):
        t = sm.ask_trial(study)
        assert t.user_attrs.get("startup_coverage") is True
        enqueued_families.append(t.user_attrs.get("family"))
        sm.tell_trial(study, t.number, state="COMPLETE", value=0.8)
    assert enqueued_families == ["logistic_regression", "random_forest", "xgboost"]

    # Restart / reopen must NOT enqueue startup trials again
    reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    treg2 = OptunaTrialRegistry(reg2)
    sm2 = OptunaStudyManager(valid_agent_config, study_db, treg2)
    study2, _ = sm2.ensure_study_initialized("camp-study-01")
    t4 = sm2.ask_trial(study2)
    assert t4.user_attrs.get("startup_coverage") is not True


def test_missing_study_storage_and_incompatible_study_fail_closed(tmp_path, valid_agent_config):
    reg_db = tmp_path / "campaigns.sqlite3"
    study_db = tmp_path / "optuna.sqlite3"
    reg = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    reg.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-study-02",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg = OptunaTrialRegistry(reg)
    sm = OptunaStudyManager(valid_agent_config, study_db, treg)
    sm.ensure_study_initialized("camp-study-02")
    sm.close()

    # Deleting study DB must fail closed rather than silently creating a replacement
    study_db.unlink()
    with pytest.raises(PersistenceError, match="missing"):
        sm.ensure_study_initialized("camp-study-02")

    # Incompatible sampler config rejected
    study_db2 = tmp_path / "optuna_ok.sqlite3"
    reg_b = CampaignRegistry(SqliteCampaignRegistry(tmp_path / "camp_b.sqlite3"))
    reg_b.initialize_campaign(
        valid_agent_config,
        campaign_id="camp-study-03",
        run_id="run-01",
        dataset_fingerprint=SYNTHETIC_DATASET_SHA256,
        split_manifest_id=SYNTHETIC_SPLIT_MANIFEST_SHA256,
    )
    treg_b = OptunaTrialRegistry(reg_b)
    sm_b = OptunaStudyManager(valid_agent_config, study_db2, treg_b)
    sm_b.ensure_study_initialized("camp-study-03")

    diff_cfg = valid_agent_config.model_copy(
        update={
            "optimization": valid_agent_config.optimization.model_copy(
                update={"startup_trials": 7}
            )
        }
    )
    sm_diff = OptunaStudyManager(diff_cfg, study_db2, treg_b)
    with pytest.raises(CampaignConfigurationMismatchError):
        sm_diff.ensure_study_initialized("camp-study-03")


def test_study_manager_rejects_production_mode(tmp_path, valid_agent_config):
    prod_cfg = valid_agent_config.model_copy(
        update={
            "project": valid_agent_config.project.model_copy(
                update={"execution_mode": ExecutionMode.PRODUCTION}
            )
        }
    )
    reg = CampaignRegistry(SqliteCampaignRegistry(tmp_path / "prod.sqlite3"))
    with pytest.raises(ProductionModeUnsupportedError):
        OptunaStudyManager(prod_cfg, tmp_path / "opt.sqlite3", OptunaTrialRegistry(reg))
