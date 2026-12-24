"""Phase 11 evaluator scenarios, replay idempotency, isolation, and private tampering tests (Section 34)."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from agent.errors import FinalProjectionError
from agent.final_approval.models import (
    FinalApprovalOutcome,
    FinalEvaluationExecutionStatus,
    FinalEvaluationVerdict,
    FinalEvaluatorScenario,
)
from agent.mocks.final_evaluator import MockFinalEvaluator
from tests.agent.phase11_helpers import make_frozen_campaign_env, sha256_hex


@pytest.mark.parametrize(
    ("scenario", "exp_status", "exp_verdict", "exp_outcome", "exp_ref"),
    [
        (FinalEvaluatorScenario.PASS, FinalEvaluationExecutionStatus.COMPLETED, FinalEvaluationVerdict.PASS, FinalApprovalOutcome.MOCK_FINAL_APPROVED, True),
        (FinalEvaluatorScenario.FAIL, FinalEvaluationExecutionStatus.COMPLETED, FinalEvaluationVerdict.FAIL, FinalApprovalOutcome.MOCK_FINAL_REJECTED, False),
        (FinalEvaluatorScenario.INCONCLUSIVE, FinalEvaluationExecutionStatus.COMPLETED, FinalEvaluationVerdict.INCONCLUSIVE, FinalApprovalOutcome.MOCK_FINAL_INCONCLUSIVE, False),
        (FinalEvaluatorScenario.CONTROLLED_EXECUTION_FAILURE, FinalEvaluationExecutionStatus.FAILED, None, FinalApprovalOutcome.MOCK_FINAL_FAILED, False),
        (FinalEvaluatorScenario.INTERRUPTED_OR_UNKNOWN, FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN, None, FinalApprovalOutcome.MOCK_FINAL_UNKNOWN, False),
    ],
)
def test_evaluator_scenarios_and_single_invocation_replay(
    tmp_path: Path,
    valid_agent_config,
    scenario: FinalEvaluatorScenario,
    exp_status: FinalEvaluationExecutionStatus,
    exp_verdict: FinalEvaluationVerdict | None,
    exp_outcome: FinalApprovalOutcome,
    exp_ref: bool,
) -> None:
    cid = f"camp-p11-sc-{scenario.value[:10].replace('_', '-')}"
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id=cid)
    auth, _ = env["operator"].issue_authorization(campaign_id=cid, handover=env["handover"])
    evaluator = MockFinalEvaluator(scenario=scenario)

    pub, app_ref, dec, executed = env["final_service"].execute_reserved_evaluation(
        cid, evaluator=evaluator, authorization_id=auth.authorization_id
    )
    assert executed is True
    assert evaluator.invocation_count == 1
    assert pub.execution_status == exp_status
    assert pub.verdict == exp_verdict
    assert pub.terminal_outcome == exp_outcome
    assert (app_ref is not None) is exp_ref
    assert dec.terminal_outcome == exp_outcome

    # Replay never calls evaluator again
    pub2, app2, dec2, executed2 = env["final_service"].execute_reserved_evaluation(
        cid, evaluator=evaluator, authorization_id=auth.authorization_id
    )
    assert executed2 is False
    assert evaluator.invocation_count == 1
    assert (pub2, app2, dec2) == (pub, app_ref, dec)


def test_mock_evaluator_isolated_imports_no_ml_or_dataset_libs(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-iso")
    auth, _ = env["operator"].issue_authorization(campaign_id="camp-p11-iso", handover=env["handover"])
    op, _ = env["final_service"].reserve_final_evaluation("camp-p11-iso", authorization_id=auth.authorization_id)
    repo = Path(__file__).resolve().parents[2]
    code = (
        "import sys; "
        "from agent.final_approval.models import FinalEvaluatorScenario, MockFinalEvaluationRequest, MockFinalEvaluationReservation; "
        "from agent.mocks.final_evaluator import MockFinalEvaluator; "
        f"req = MockFinalEvaluationRequest.model_validate_json({op.request.model_dump_json()!r}); "
        f"res = MockFinalEvaluationReservation.model_validate_json({op.reservation.model_dump_json()!r}); "
        "ev = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS); "
        "priv = ev.evaluate_reserved(request=req, reservation=res); "
        "assert priv.verdict.value == 'PASS' and ev.invocation_count == 1; "
        "forbidden = [m for m in ('sklearn', 'xgboost', 'joblib', 'ml', 'mlflow') if m in sys.modules]; "
        "assert not forbidden, f'Unexpected modules imported: {forbidden}'"
    )
    r = subprocess.run([sys.executable, "-B", "-c", code], cwd=str(repo), capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr


def test_tampered_private_result_in_db_blocks_replay_and_projection(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-tpriv")
    auth, _ = env["operator"].issue_authorization(campaign_id="camp-p11-tpriv", handover=env["handover"])
    evaluator = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    env["final_service"].execute_reserved_evaluation("camp-p11-tpriv", evaluator=evaluator)

    priv = env["final_service"].repository.get_private_result("camp-p11-tpriv")
    assert priv is not None
    tampered_priv = priv.model_copy(update={"private_result_digest": sha256_hex("bad-priv")})
    conn = sqlite3.connect(env["reg_db"])
    conn.execute(
        "UPDATE synthetic_final_private_results SET record_json = ? WHERE campaign_id = ?;",
        (tampered_priv.model_dump_json(), "camp-p11-tpriv"),
    )
    conn.commit()
    conn.close()

    with pytest.raises(FinalProjectionError):
        env["final_service"].execute_reserved_evaluation("camp-p11-tpriv", evaluator=evaluator)
    assert evaluator.invocation_count == 1
