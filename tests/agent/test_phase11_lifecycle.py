"""Phase 11 terminal lifecycle, MockApprovedReference, transition matrix, and post-terminal guards (Section 36)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent.errors import ChampionFreezeConflictError, FinalApprovalError, IntegrityIncidentError
from agent.final_approval.lifecycle import (
    assert_not_terminal_state,
    validate_final_lifecycle_transition,
)
from agent.final_approval.models import (
    FinalApprovalLifecycleState,
    FinalApprovalOutcome,
    FinalEvaluatorScenario,
)
from agent.final_approval.projection import build_mock_approved_reference
from agent.final_approval.service import FinalApprovalService
from agent.final_approval.verification import verify_approved_reference_integrity
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.registry import CampaignRegistry
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env


@pytest.mark.parametrize(
    ("scenario", "exp_state", "exp_has_ref"),
    [
        (FinalEvaluatorScenario.PASS, FinalApprovalLifecycleState.MOCK_FINAL_APPROVED, True),
        (FinalEvaluatorScenario.FAIL, FinalApprovalLifecycleState.MOCK_FINAL_REJECTED, False),
        (FinalEvaluatorScenario.INCONCLUSIVE, FinalApprovalLifecycleState.MOCK_FINAL_INCONCLUSIVE, False),
        (FinalEvaluatorScenario.CONTROLLED_EXECUTION_FAILURE, FinalApprovalLifecycleState.MOCK_FINAL_FAILED, False),
        (FinalEvaluatorScenario.INTERRUPTED_OR_UNKNOWN, FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN, False),
    ],
)
def test_terminal_states_and_approved_reference_exclusivity(
    tmp_path: Path,
    valid_agent_config,
    scenario: FinalEvaluatorScenario,
    exp_state: FinalApprovalLifecycleState,
    exp_has_ref: bool,
) -> None:
    cid = f"camp-p11-lf-{scenario.value[:8].replace('_', '-')}"
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id=cid)
    svc: FinalApprovalService = env["final_service"]
    auth, _ = env["operator"].issue_authorization(campaign_id=cid, handover=env["handover"])

    assert svc.inspect_status(cid).lifecycle_state == FinalApprovalLifecycleState.MOCK_AUTHORIZED

    evaluator = MockFinalEvaluator(scenario=scenario)
    pub, app_ref, dec, _ = svc.execute_reserved_evaluation(cid, evaluator=evaluator)
    assert dec.terminal_state == exp_state
    assert (app_ref is not None) is exp_has_ref

    if not exp_has_ref:
        with pytest.raises(Exception):
            build_mock_approved_reference(freeze=env["freeze"], authorization=auth, public_result=pub)
    else:
        assert app_ref is not None
        assert verify_approved_reference_integrity(
            app_ref, public_result=pub, authorization=auth, freeze=env["freeze"]
        )

    # Restart persistence preserves terminal state & outcomes identically
    reg2 = CampaignRegistry(SqliteCampaignRegistry(env["reg_db"]))
    svc2 = FinalApprovalService(config=valid_agent_config, campaign_registry=reg2)
    assert svc2.inspect_status(cid).lifecycle_state == exp_state
    assert svc2.get_terminal_decision(cid) == dec
    assert svc2.get_approved_reference(cid) == app_ref


def test_invalid_transitions_and_post_terminal_rejections(
    tmp_path: Path, valid_agent_config
) -> None:
    # Transition matrix prohibitions
    with pytest.raises(IntegrityIncidentError, match="Forbidden Phase 11 lifecycle transition"):
        validate_final_lifecycle_transition(
            FinalApprovalLifecycleState.FROZEN_AWAITING_AUTHORIZATION,
            FinalApprovalLifecycleState.MOCK_FINAL_APPROVED,
        )
    for tstate in (
        FinalApprovalLifecycleState.MOCK_FINAL_APPROVED,
        FinalApprovalLifecycleState.MOCK_FINAL_REJECTED,
        FinalApprovalLifecycleState.MOCK_FINAL_INCONCLUSIVE,
        FinalApprovalLifecycleState.MOCK_FINAL_FAILED,
        FinalApprovalLifecycleState.MOCK_FINAL_UNKNOWN,
    ):
        with pytest.raises(IntegrityIncidentError):
            validate_final_lifecycle_transition(tstate, FinalApprovalLifecycleState.MOCK_FINAL_RESERVED)
        with pytest.raises(FinalApprovalError):
            assert_not_terminal_state(tstate, action="reopen_training")

    # End-to-end post-terminal training, freeze replacement, and evaluation repetition rejection
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-post")
    svc: FinalApprovalService = env["final_service"]
    env["operator"].issue_authorization(campaign_id="camp-p11-post", handover=env["handover"])
    evaluator = MockFinalEvaluator(scenario=FinalEvaluatorScenario.FAIL)
    pub1, _, dec1, _ = svc.execute_reserved_evaluation("camp-p11-post", evaluator=evaluator)
    assert pub1.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_REJECTED

    # 1. Optimization/training cannot reopen after terminal rejection
    assert env["registry"].get_campaign("camp-p11-post").optimization_closed is True
    assert svc.inspect_status("camp-p11-post").optimization_reopened is False
    from agent.mock_contracts import MockScenario, SyntheticRuntimeFacts
    from agent.mocks.trainer import MockTrainer
    from agent.orchestration.controller import AutonomousCampaignController

    t_post = MockTrainer(
        trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs,
        scenario=MockScenario.PASS,
    )
    ctrl_post = AutonomousCampaignController(
        config=valid_agent_config,
        campaign_registry=env["registry"],
        trainer=t_post,
        judge=None,
        provenance_provider=t_post,
        runtime_facts=SyntheticRuntimeFacts(trusted_n_jobs=valid_agent_config.resource_policy.runtime_n_jobs),
        optuna_storage_path=env["study_db"],
        campaign_id="camp-p11-post",
        run_id="run-p11-post-reopen",
    )
    b_post_before = env["registry"].get_budget_snapshot("camp-p11-post")
    try:
        ctrl_post.initialize_campaign()
        reopen_res = ctrl_post.run_campaign(max_steps=1)
        assert reopen_res.steps_executed == 0
        assert (
            env["registry"].get_budget_snapshot("camp-p11-post").total_reservations_used
            == b_post_before.total_reservations_used
        )
    finally:
        ctrl_post.close()

    # 2. Freeze cannot be replaced after terminal outcome (conflicting freeze fails closed)
    from agent.errors import FinalAuthorizationError

    with pytest.raises(FinalAuthorizationError):
        svc.verify_frozen_campaign("camp-p11-nonexistent")
    from agent.selection.freeze import build_frozen_champion_record
    from agent.selection.service import SelectionService

    sel_svc = SelectionService(config=valid_agent_config, campaign_registry=env["registry"])
    orig_freeze = env["freeze"]
    assert orig_freeze is not None
    # Conflicting replacement freeze fails closed with ChampionFreezeConflictError
    from agent.selection.models import (
        ImmutableFreezeIntent,
        compute_freeze_digest,
        compute_freeze_intent_digest,
    )

    alt_cand = env["snapshot"].optimized_candidates[-1]
    intent_dict = ImmutableFreezeIntent.from_frozen_record(orig_freeze).model_dump(mode="json")
    intent_dict["selected_experiment_id"] = alt_cand.experiment_id
    intent_dict["selected_model_type"] = alt_cand.model_type
    intent_dict["selected_artifact_id"] = alt_cand.artifact_id
    new_intent_dig = compute_freeze_intent_digest(intent_dict)
    pre_f = orig_freeze.model_dump(mode="json")
    pre_f.update(
        {
            "selected_experiment_id": alt_cand.experiment_id,
            "selected_model_type": alt_cand.model_type,
            "selected_artifact_id": alt_cand.artifact_id,
            "freeze_intent_digest": new_intent_dig,
            "freeze_id": f"freeze-{new_intent_dig[:16]}",
        }
    )
    bad_freeze = orig_freeze.model_validate({**pre_f, "freeze_digest": compute_freeze_digest(pre_f)})
    with pytest.raises(ChampionFreezeConflictError):
        sel_svc.repository.persist_freeze_atomically(
            campaign_id="camp-p11-post",
            build_freeze_fn=lambda _conn: bad_freeze,
        )

    # 3. Evaluation cannot repeat after terminal state
    pub2, app2, dec2, exec2 = svc.execute_reserved_evaluation("camp-p11-post", evaluator=evaluator)
    assert exec2 is False
    assert evaluator.invocation_count == 1
    assert (pub2, app2, dec2) == (pub1, None, dec1)
