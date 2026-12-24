"""Phase 10 deterministic barrier-synchronized SQLite concurrency tests (Section 41)."""

from __future__ import annotations

from pathlib import Path
import threading

from agent.errors import ChampionFreezeConflictError, IntegrityIncidentError
from agent.optimization.study_manager import OptunaStudyManager
from agent.optimization.trial_registry import OptunaTrialRegistry
from agent.registry import CampaignRegistry
from agent.selection.models import (
    SelectionOutcomeStatus,
    SyntheticValidationVerdict,
)
from agent.selection.service import SelectionService
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase10_helpers import make_closed_handover_env, sign_feedback_with_overrides


def test_concurrent_identical_feedback_ingestion_across_two_connections(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-conc-fb-ok"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=3)
    ctrl = env["controller"]
    reg_db = env["reg_db"]
    study_db = env["study_db"]
    handover = env["handover"]
    snap = env["service"].build_selection_snapshot(handover)
    env["service"].create_evaluation_plan(handover)
    cand = snap.optimized_candidates[0]
    fb = env["judge"].evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass")
    ctrl.close()

    barrier = threading.Barrier(2)
    results: list[tuple[str, bool]] = []
    errors: list[Exception] = []

    def _worker() -> None:
        reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
        tr2 = OptunaTrialRegistry(reg2)
        sm2 = OptunaStudyManager(valid_agent_config, study_db, tr2)
        svc2 = SelectionService(
            config=valid_agent_config,
            campaign_registry=reg2,
            trial_registry=tr2,
            study_manager=sm2,
        )
        try:
            persisted, created = svc2.ingest_synthetic_feedback(
                handover,
                fb,
                _pre_tx_hook=lambda: barrier.wait(timeout=10),
            )
            results.append((persisted.validation_eval_id, created))
        except Exception as exc:  # pragma: no cover - asserted empty below
            errors.append(exc)
        finally:
            sm2.close()

    t1 = threading.Thread(target=_worker)
    t2 = threading.Thread(target=_worker)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert not errors
    assert len(results) == 2
    created_flags = sorted(r[1] for r in results)
    assert created_flags == [False, True]


def test_concurrent_conflicting_feedback_ingestion_blocks_integrity(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-conc-fb-bad"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=3)
    ctrl = env["controller"]
    reg_db = env["reg_db"]
    study_db = env["study_db"]
    handover = env["handover"]
    snap = env["service"].build_selection_snapshot(handover)
    env["service"].create_evaluation_plan(handover)
    cand = snap.optimized_candidates[0]
    fb_pass = env["judge"].evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass", eval_suffix="c1")
    fb_fail = sign_feedback_with_overrides(
        fb_pass,
        validation_eval_id="eval-conc-conflict-c2",
        verdict=SyntheticValidationVerdict.FAIL,
        eligible_indication=False,
        reason_codes=("SYNTHETIC_COMPLETED_FAIL",),
    )
    ctrl.close()

    barrier = threading.Barrier(2)
    outcomes: list[tuple[str, object]] = []

    def _worker(tag: str, payload) -> None:
        reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
        tr2 = OptunaTrialRegistry(reg2)
        sm2 = OptunaStudyManager(valid_agent_config, study_db, tr2)
        svc2 = SelectionService(
            config=valid_agent_config,
            campaign_registry=reg2,
            trial_registry=tr2,
            study_manager=sm2,
        )
        try:
            persisted, created = svc2.ingest_synthetic_feedback(
                handover,
                payload,
                _pre_tx_hook=lambda: barrier.wait(timeout=10),
            )
            outcomes.append((tag, ("ok", persisted.validation_eval_id, created)))
        except IntegrityIncidentError:
            outcomes.append((tag, "integrity_blocked"))
        finally:
            sm2.close()

    t1 = threading.Thread(target=_worker, args=("pass", fb_pass))
    t2 = threading.Thread(target=_worker, args=("fail", fb_fail))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert len(outcomes) == 2
    assert any(o[1] == "integrity_blocked" for o in outcomes)

    reg_check = CampaignRegistry(SqliteCampaignRegistry(reg_db))
    assert reg_check.get_campaign(cid).blocked_integrity is True


def test_concurrent_freeze_attempts_produce_single_immutable_record(
    tmp_path: Path, valid_agent_config
) -> None:
    cid = "camp-p10-conc-freeze"
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id=cid, steps=4)
    ctrl = env["controller"]
    reg_db = env["reg_db"]
    study_db = env["study_db"]
    handover = env["handover"]
    svc = env["service"]
    snap = svc.build_selection_snapshot(handover)
    svc.create_evaluation_plan(handover)
    for idx, cand in enumerate(snap.optimized_candidates):
        fb = env["judge"].evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass", eval_suffix=f"cf{idx}")
        svc.ingest_synthetic_feedback(handover, fb)
    svc.close_synthetic_evidence_set(handover)
    svc.select_champion(handover)
    ctrl.close()

    barrier = threading.Barrier(2)
    freeze_results: list[tuple[str, bool]] = []
    errors: list[Exception] = []

    def _freeze_worker() -> None:
        reg2 = CampaignRegistry(SqliteCampaignRegistry(reg_db))
        tr2 = OptunaTrialRegistry(reg2)
        sm2 = OptunaStudyManager(valid_agent_config, study_db, tr2)
        svc2 = SelectionService(
            config=valid_agent_config,
            campaign_registry=reg2,
            trial_registry=tr2,
            study_manager=sm2,
        )
        try:
            rec, created = svc2.freeze_champion(
                handover,
                _pre_tx_hook=lambda: barrier.wait(timeout=10),
            )
            freeze_results.append((rec.freeze_digest, created))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            sm2.close()

    t1 = threading.Thread(target=_freeze_worker)
    t2 = threading.Thread(target=_freeze_worker)
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)

    assert not errors
    assert len(freeze_results) == 2
    assert freeze_results[0][0] == freeze_results[1][0]
    assert sorted(r[1] for r in freeze_results) == [False, True]
