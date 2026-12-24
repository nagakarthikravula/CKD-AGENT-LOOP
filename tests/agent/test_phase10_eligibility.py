"""Phase 10 candidate eligibility policy & feedback verification tests (Section 48)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.errors import IntegrityIncidentError, SelectionEvidenceError
from agent.mocks.selection_judge import MockSelectionJudge, make_synthetic_validation_feedback
from agent.registry_models import ExperimentCategory, LogicalExperimentState
from agent.selection.eligibility import (
    evaluate_candidate_eligibility,
    validate_feedback_pre_ingestion,
)
from agent.selection.models import (
    CandidateEvidenceState,
    SelectionOutcomeStatus,
    SyntheticEvaluationStatus,
    SyntheticFeedbackAdapter,
    SyntheticValidationVerdict,
)
from tests.agent.phase10_helpers import (
    make_candidate_evidence,
    make_closed_handover_env,
    make_evidence_set_for_snapshot,
    make_plan_for_snapshot,
    make_synthetic_snapshot,
    sha256_hex,
    sign_feedback_with_overrides,
)


def test_eligibility_outcomes_across_verdicts_and_dummy_baseline() -> None:
    snap = make_synthetic_snapshot()
    plan = make_plan_for_snapshot(snap)
    ev_set = make_evidence_set_for_snapshot(snap, plan=plan)
    adapter = SyntheticFeedbackAdapter()
    judge = MockSelectionJudge()

    # 1. Eligible PASS + COMPLETED + SUCCEEDED
    cand_pass = snap.optimized_candidates[0]
    fb_pass = adapter.normalize(judge.evaluate_candidate(snapshot=snap, candidate=cand_pass, scenario="eligible_pass"))
    dec_pass = evaluate_candidate_eligibility(
        cand_pass,
        snapshot=snap,
        plan=plan,
        evidence_set=ev_set,
        feedback=fb_pass,
        campaign_blocked_integrity=False,
    )
    assert dec_pass.eligible is True
    assert dec_pass.integrity_conflict is False
    assert dec_pass.evidence_state == CandidateEvidenceState.EVALUATED_TERMINAL

    # 2. FAIL, INCONCLUSIVE, FAILED, INTERRUPTED all ineligible
    for scenario_name in ("fail", "inconclusive", "failed_eval", "interrupted_eval"):
        fb = adapter.normalize(judge.evaluate_candidate(snapshot=snap, candidate=cand_pass, scenario=scenario_name))
        dec = evaluate_candidate_eligibility(
            cand_pass,
            snapshot=snap,
            plan=plan,
            evidence_set=ev_set,
            feedback=fb,
            campaign_blocked_integrity=False,
        )
        assert dec.eligible is False, scenario_name
        assert dec.integrity_conflict is False

    # 3. Non-COMPLETED status paired with PASS verdict rejected (ineligible!)
    non_completed_pass = make_synthetic_validation_feedback(
        snapshot=snap,
        candidate=cand_pass,
        validation_eval_id="eval-noncomp-pass",
        evaluation_status=SyntheticEvaluationStatus.INTERRUPTED,
        verdict=SyntheticValidationVerdict.PASS,
        eligible_indication=True,
    )
    dec_noncomp = evaluate_candidate_eligibility(
        cand_pass,
        snapshot=snap,
        plan=plan,
        evidence_set=ev_set,
        feedback=adapter.normalize(non_completed_pass),
        campaign_blocked_integrity=False,
    )
    assert dec_noncomp.eligible is False

    # 4. dummy_prior baseline excluded even with synthetic PASS verdict!
    base = snap.baseline_candidate
    fb_base_pass = make_synthetic_validation_feedback(
        snapshot=snap,
        candidate=base,
        validation_eval_id="eval-base-pass",
        evaluation_status=SyntheticEvaluationStatus.COMPLETED,
        verdict=SyntheticValidationVerdict.PASS,
        eligible_indication=True,
    )
    dec_base = evaluate_candidate_eligibility(
        base,
        snapshot=snap,
        plan=plan,
        evidence_set=ev_set,
        feedback=adapter.normalize(fb_base_pass),
        campaign_blocked_integrity=False,
    )
    assert dec_base.eligible is False
    assert "BASELINE_EXCLUDED_DUMMY_PRIOR" in dec_base.reason_codes


def test_eligibility_detects_all_identity_and_provenance_mismatches() -> None:
    cand = make_candidate_evidence("exp-mismatch-opt", model_type="xgboost", oof_auroc=0.91)
    snap = make_synthetic_snapshot(candidates=(cand,))
    plan = make_plan_for_snapshot(snap)
    ev_set = make_evidence_set_for_snapshot(snap, plan=plan)
    adapter = SyntheticFeedbackAdapter()
    base_fb = make_synthetic_validation_feedback(snapshot=snap, candidate=cand, validation_eval_id="eval-base-ok")

    mismatch_cases = [
        {"campaign_id": "other-campaign"},
        {"experiment_id": "other-experiment"},
        {"attempt": 2},
        {"artifact_id": "other-artifact"},
        {"artifact_sha256": sha256_hex("wrong-art-sha")},
        {"provenance_sha256": sha256_hex("wrong-prov-sha")},
        {"dataset_fingerprint": sha256_hex("wrong-ds")},
        {"split_manifest_id": sha256_hex("wrong-split")},
        {"handover_digest": sha256_hex("wrong-handover")},
        {"synthetic_validation_policy_version": "phase10-mock-validation-policy-9.9"},
    ]
    for idx, updates in enumerate(mismatch_cases):
        bad_fb = sign_feedback_with_overrides(base_fb, **updates)
        norm = adapter.normalize(bad_fb)
        dec = evaluate_candidate_eligibility(
            cand,
            snapshot=snap,
            plan=plan,
            evidence_set=ev_set,
            feedback=norm,
            campaign_blocked_integrity=False,
        )
        assert dec.eligible is False, updates
        assert dec.integrity_conflict is True, updates
        assert dec.evidence_state == CandidateEvidenceState.REJECTED_INTEGRITY

        # Pre-ingestion validation also fails closed before persisting corrupted feedback
        with pytest.raises((SelectionEvidenceError, IntegrityIncidentError)):
            validate_feedback_pre_ingestion(bad_fb, snap, plan=plan, adapter=adapter)


def test_eligibility_handles_missing_feedback_and_not_in_closed_set() -> None:
    cand1 = make_candidate_evidence("exp-set-c1", oof_auroc=0.84)
    cand2 = make_candidate_evidence("exp-set-c2", oof_auroc=0.89)
    snap = make_synthetic_snapshot(candidates=(cand1, cand2))
    # Explicit fixed plan covering only cand1
    plan = make_plan_for_snapshot(snap, expected_ids=("exp-set-c1",))
    ev_set = make_evidence_set_for_snapshot(snap, plan=plan)

    dec1 = evaluate_candidate_eligibility(
        cand1,
        snapshot=snap,
        plan=plan,
        evidence_set=ev_set,
        feedback=None,
        campaign_blocked_integrity=False,
    )
    assert dec1.eligible is False
    assert dec1.evidence_state == CandidateEvidenceState.AWAITING_FEEDBACK

    dec2 = evaluate_candidate_eligibility(
        cand2,
        snapshot=snap,
        plan=plan,
        evidence_set=ev_set,
        feedback=None,
        campaign_blocked_integrity=False,
    )
    assert dec2.eligible is False
    assert dec2.evidence_state == CandidateEvidenceState.NOT_IN_EVALUATION_SET


def test_identical_and_conflicting_feedback_replay_in_repository(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_closed_handover_env(tmp_path, valid_agent_config, campaign_id="camp-p10-replay", steps=3)
    ctrl = env["controller"]
    svc = env["service"]
    reg = env["registry"]
    handover = env["handover"]
    judge = env["judge"]
    try:
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        cand = snap.optimized_candidates[0]
        fb = judge.evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass")

        first, created1 = svc.ingest_synthetic_feedback(handover, fb)
        second, created2 = svc.ingest_synthetic_feedback(handover, fb)
        assert created1 is True
        assert created2 is False
        assert first == second

        # Conflicting replay under same candidate+attempt+handover with changed verdict blocks integrity!
        conflict = sign_feedback_with_overrides(
            fb,
            validation_eval_id="eval-conflicting-002",
            verdict=SyntheticValidationVerdict.FAIL,
            eligible_indication=False,
            reason_codes=("SYNTHETIC_COMPLETED_FAIL",),
        )
        with pytest.raises(IntegrityIncidentError):
            svc.ingest_synthetic_feedback(handover, conflict)

        assert reg.get_campaign("camp-p10-replay").blocked_integrity is True
        status = svc.inspect_status(handover)
        assert status.selection_state == SelectionOutcomeStatus.BLOCKED_INTEGRITY
        assert status.blocked_integrity is True
    finally:
        ctrl.close()


def test_selection_operations_reject_unclosed_campaign_and_do_not_reopen_optimization(
    tmp_path: Path, valid_agent_config
) -> None:
    from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
    from agent.mocks.trainer import MockTrainer
    from agent.orchestration.controller import AutonomousCampaignController
    from agent.registry import CampaignRegistry
    from agent.selection.service import SelectionService
    from agent.storage.sqlite_registry import SqliteCampaignRegistry

    reg = CampaignRegistry(SqliteCampaignRegistry(tmp_path / "open_cmp.sqlite3"))
    facts = SyntheticRuntimeFacts(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs)
    trainer = MockTrainer(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs, scenario=MockScenario.PASS)
    ctrl = AutonomousCampaignController(
        config=valid_agent_config,
        campaign_registry=reg,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=facts,
        optuna_storage_path=tmp_path / "open_opt.sqlite3",
        campaign_id="camp-p10-open",
        run_id="run-p10-open",
    )
    try:
        ctrl.initialize_campaign()
        ctrl.run_campaign(max_steps=3)

        # Unclosed campaign must refuse selection operations cleanly
        reg_service = SelectionService(
            config=valid_agent_config,
            campaign_registry=reg,
            trial_registry=ctrl.trial_registry,
            study_manager=ctrl.study_manager,
        )
        from agent.errors import SelectionEvidenceError

        snap_tmp_fb = {
            "validation_eval_id": "eval-open-block",
            "campaign_id": "camp-p10-open",
            "run_id": "run-open",
            "experiment_id": "exp-missing",
            "attempt": 1,
            "artifact_id": "art-missing",
            "artifact_sha256": sha256_hex("a"),
            "provenance_sha256": sha256_hex("p"),
            "dataset_fingerprint": snap.dataset_fingerprint if False else reg.get_campaign("camp-p10-open").dataset_fingerprint,
            "split_manifest_id": reg.get_campaign("camp-p10-open").split_manifest_id,
            "handover_digest": sha256_hex("h"),
            "synthetic_validation_policy_version": "phase10-mock-validation-policy-1.0",
            "evaluation_status": "COMPLETED",
            "verdict": "PASS",
            "eligible_indication": True,
            "reason_codes": ["SYNTHETIC_PASS_COMPLETED"],
            "synthetic_audit_ref": "mock-audit:open",
        }
        from agent.selection.models import SyntheticValidationFeedback, compute_synthetic_feedback_digest

        open_fb = SyntheticValidationFeedback.model_validate(
            {**snap_tmp_fb, "feedback_evidence_digest": compute_synthetic_feedback_digest(snap_tmp_fb)}
        )
        with pytest.raises((SelectionEvidenceError, IntegrityIncidentError)):
            reg_service.repository.ingest_feedback_idempotently(open_fb)

        # Close permanently, complete freeze, and verify optimization never reopens and runs 0 additional steps
        ctrl.request_permanent_stop(reason="Closed permanently")
        handover = ctrl.build_development_handover()
        svc = SelectionService(
            config=valid_agent_config,
            campaign_registry=reg,
            trial_registry=ctrl.trial_registry,
            study_manager=ctrl.study_manager,
        )
        snap = svc.build_selection_snapshot(handover)
        svc.create_evaluation_plan(handover)
        res_before = reg.get_budget_snapshot("camp-p10-open").total_reservations_used
        for idx, cand in enumerate(snap.optimized_candidates):
            fb = MockSelectionJudge().evaluate_candidate(snapshot=snap, candidate=cand, scenario="eligible_pass", eval_suffix=f"op{idx}")
            svc.ingest_synthetic_feedback(handover, fb)
        svc.close_synthetic_evidence_set(handover)
        svc.select_champion(handover)
        svc.freeze_champion(handover)

        # Verify optimization stays permanently closed and run_step refuses new work / consumes 0 reservations
        assert reg.get_campaign("camp-p10-open").optimization_closed is True
        step_after = ctrl.run_step()
        assert step_after.step_executed is False
        assert step_after.optimization_step is None
        assert reg.get_budget_snapshot("camp-p10-open").total_reservations_used == res_before
    finally:
        ctrl.close()
