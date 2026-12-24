"""Isolated deterministic MockFinalEvaluator for Phase 11 (zero real data/models/Judge runtime)."""

from __future__ import annotations

import threading
from typing import Callable

from agent.final_approval.models import (
    FINAL_PRIVATE_RESULT_SCHEMA_VERSION,
    FinalEvaluationExecutionStatus,
    FinalEvaluationVerdict,
    FinalEvaluatorScenario,
    MockFinalEvaluationRequest,
    MockFinalEvaluationReservation,
    MockPrivateFinalEvaluationRecord,
    SYNTHETIC_FINAL_CONTRACT_VERSION,
    compute_private_result_digest,
)
from agent.final_approval.verification import (
    verify_evaluation_request_integrity,
    verify_reservation_integrity,
)
from agent.registry import utc_now_iso
from agent.selection.models import canonical_json_sha256


class MockFinalEvaluator:
    """Isolated synthetic final evaluator returning private evidence without accessing real files."""

    def __init__(
        self,
        *,
        scenario: FinalEvaluatorScenario = FinalEvaluatorScenario.PASS,
        on_invoke_hook: Callable[[MockFinalEvaluationReservation], None] | None = None,
    ) -> None:
        self.scenario = FinalEvaluatorScenario(scenario)
        self._on_invoke_hook = on_invoke_hook
        self._lock = threading.Lock()
        self._invocation_count = 0

    @property
    def invocation_count(self) -> int:
        with self._lock:
            return self._invocation_count

    def evaluate_reserved(
        self,
        *,
        request: MockFinalEvaluationRequest,
        reservation: MockFinalEvaluationReservation,
    ) -> MockPrivateFinalEvaluationRecord:
        """Verify request/reservation integrity & execute deterministic synthetic final scenario."""

        checked_req = verify_evaluation_request_integrity(request)
        checked_res = verify_reservation_integrity(reservation, request=checked_req)

        with self._lock:
            self._invocation_count += 1

        if self._on_invoke_hook is not None:
            self._on_invoke_hook(checked_res)

        now = utc_now_iso()
        sc = self.scenario
        if sc == FinalEvaluatorScenario.PASS:
            exec_status = FinalEvaluationExecutionStatus.COMPLETED
            verdict: FinalEvaluationVerdict | None = FinalEvaluationVerdict.PASS
            codes = ("SYNTHETIC_FINAL_PASS_COMPLETED",)
            metrics = {
                "synthetic_holdout_auroc": 0.8712,
                "synthetic_holdout_pr_auc": 0.8425,
                "synthetic_holdout_brier": 0.128,
            }
            err_code = None
            err_sum = None
        elif sc == FinalEvaluatorScenario.FAIL:
            exec_status = FinalEvaluationExecutionStatus.COMPLETED
            verdict = FinalEvaluationVerdict.FAIL
            codes = ("SYNTHETIC_FINAL_GATE_FAILED",)
            metrics = {
                "synthetic_holdout_auroc": 0.612,
                "synthetic_holdout_pr_auc": 0.551,
                "synthetic_holdout_brier": 0.241,
            }
            err_code = None
            err_sum = None
        elif sc == FinalEvaluatorScenario.INCONCLUSIVE:
            exec_status = FinalEvaluationExecutionStatus.COMPLETED
            verdict = FinalEvaluationVerdict.INCONCLUSIVE
            codes = ("SYNTHETIC_FINAL_EVIDENCE_INCONCLUSIVE",)
            metrics = {
                "synthetic_holdout_auroc": 0.741,
                "synthetic_holdout_pr_auc": 0.701,
                "synthetic_holdout_brier": 0.185,
            }
            err_code = None
            err_sum = None
        elif sc == FinalEvaluatorScenario.CONTROLLED_EXECUTION_FAILURE:
            exec_status = FinalEvaluationExecutionStatus.FAILED
            verdict = None
            codes = ("SYNTHETIC_FINAL_EXECUTION_FAILED",)
            metrics = {}
            err_code = "MOCK_EVALUATOR_CONTROLLED_FAILURE"
            err_sum = "Deterministic controlled synthetic final execution failure"
        else:
            exec_status = FinalEvaluationExecutionStatus.INTERRUPTED_OR_UNKNOWN
            verdict = None
            codes = ("SYNTHETIC_FINAL_EXECUTION_INTERRUPTED",)
            metrics = {}
            err_code = "MOCK_EVALUATOR_INTERRUPTED"
            err_sum = "Deterministic synthetic interruption leaving uncertain execution state"

        seed = canonical_json_sha256({
            "evaluation_op_id": checked_res.evaluation_op_id,
            "request_digest": checked_req.request_digest,
            "reservation_digest": checked_res.reservation_digest,
            "scenario": sc.value,
        })
        pid = f"fpriv-{seed[:16]}"
        pre_hash = {
            "synthetic_contract_version": SYNTHETIC_FINAL_CONTRACT_VERSION,
            "private_result_schema_version": FINAL_PRIVATE_RESULT_SCHEMA_VERSION,
            "execution_mode": "mock",
            "synthetic": True,
            "production_approved": False,
            "clinical_approved": False,
            "final_evaluation_authorized": False,
            "final_evaluation_performed": False,
            "synthetic_final_authorized": True,
            "synthetic_final_execution_completed": (
                exec_status == FinalEvaluationExecutionStatus.COMPLETED
            ),
            "private_result_id": pid,
            "evaluation_op_id": checked_res.evaluation_op_id,
            "authorization_id": checked_req.authorization_id,
            "campaign_id": checked_req.campaign_id,
            "freeze_id": checked_req.freeze_id,
            "freeze_digest": checked_req.freeze_digest,
            "selected_experiment_id": checked_req.selected_experiment_id,
            "selected_attempt": checked_req.selected_attempt,
            "artifact_sha256": checked_req.artifact_sha256,
            "provenance_sha256": checked_req.provenance_sha256,
            "baseline_experiment_id": checked_req.baseline_experiment_id,
            "baseline_attempt": checked_req.baseline_attempt,
            "baseline_artifact_sha256": checked_req.baseline_artifact_sha256,
            "baseline_provenance_sha256": checked_req.baseline_provenance_sha256,
            "synthetic_holdout_id": checked_req.synthetic_holdout_id,
            "synthetic_final_protocol_version": checked_req.synthetic_final_protocol_version,
            "synthetic_final_policy_version": checked_req.synthetic_final_policy_version,
            "execution_status": exec_status,
            "verdict": verdict,
            "feedback_codes": codes,
            "synthetic_diagnostic_metrics": metrics,
            "synthetic_audit_ref": f"mock-final-audit:{checked_res.evaluation_op_id}",
            "error_code": err_code,
            "error_summary": err_sum,
            "evaluated_at_utc": now,
        }
        digest = compute_private_result_digest(pre_hash)
        return MockPrivateFinalEvaluationRecord.model_validate(
            {**pre_hash, "private_result_digest": digest}
        )
