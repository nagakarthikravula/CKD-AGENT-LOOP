"""Deterministic synthetic Phase 10 mock validation feedback fixtures (zero real data or files)."""

from __future__ import annotations

from agent.selection.models import (
    SYNTHETIC_VALIDATION_POLICY_VERSION,
    SelectionCandidateEvidence,
    SelectionInputSnapshot,
    SyntheticEvaluationStatus,
    SyntheticValidationFeedback,
    SyntheticValidationVerdict,
    compute_synthetic_feedback_digest,
)


def make_synthetic_validation_feedback(
    *,
    snapshot: SelectionInputSnapshot,
    candidate: SelectionCandidateEvidence,
    validation_eval_id: str,
    run_id: str = "run-mock-val-001",
    evaluation_status: SyntheticEvaluationStatus = SyntheticEvaluationStatus.COMPLETED,
    verdict: SyntheticValidationVerdict = SyntheticValidationVerdict.PASS,
    eligible_indication: bool | None = None,
    reason_codes: tuple[str, ...] | None = None,
    override_artifact_sha256: str | None = None,
    override_provenance_sha256: str | None = None,
    override_dataset_fingerprint: str | None = None,
    override_split_manifest_id: str | None = None,
    override_handover_digest: str | None = None,
    override_campaign_id: str | None = None,
    override_experiment_id: str | None = None,
    override_attempt: int | None = None,
    override_policy_version: str | None = None,
    synthetic_audit_ref: str | None = None,
) -> SyntheticValidationFeedback:
    """Construct a schema-valid SyntheticValidationFeedback fixture with computed evidence digest."""

    eff_elig = (
        eligible_indication
        if eligible_indication is not None
        else (
            evaluation_status == SyntheticEvaluationStatus.COMPLETED
            and verdict == SyntheticValidationVerdict.PASS
        )
    )
    eff_reasons = reason_codes or (
        ("SYNTHETIC_PASS_COMPLETED",)
        if verdict == SyntheticValidationVerdict.PASS and evaluation_status == SyntheticEvaluationStatus.COMPLETED
        else (f"SYNTHETIC_{evaluation_status.value}_{verdict.value}",)
    )
    raw = {
        "synthetic_contract_version": "1.0.0-synthetic",
        "execution_mode": "mock",
        "synthetic": True,
        "production_approved": False,
        "final_evaluation_performed": False,
        "validation_eval_id": validation_eval_id,
        "campaign_id": override_campaign_id or snapshot.campaign_id,
        "run_id": run_id,
        "experiment_id": override_experiment_id or candidate.experiment_id,
        "attempt": override_attempt if override_attempt is not None else candidate.attempt,
        "artifact_id": candidate.artifact_id,
        "artifact_sha256": override_artifact_sha256 or candidate.artifact_sha256,
        "provenance_sha256": override_provenance_sha256 or candidate.provenance_sha256,
        "dataset_fingerprint": override_dataset_fingerprint or snapshot.dataset_fingerprint,
        "split_manifest_id": override_split_manifest_id or snapshot.split_manifest_id,
        "handover_digest": override_handover_digest or snapshot.handover_digest,
        "synthetic_validation_policy_version": override_policy_version or SYNTHETIC_VALIDATION_POLICY_VERSION,
        "evaluation_status": evaluation_status,
        "verdict": verdict,
        "eligible_indication": eff_elig,
        "reason_codes": eff_reasons,
        "synthetic_audit_ref": synthetic_audit_ref or f"mock-audit:{validation_eval_id}",
    }
    digest = compute_synthetic_feedback_digest(raw)
    return SyntheticValidationFeedback.model_validate(
        {**raw, "feedback_evidence_digest": digest}
    )


class MockSelectionJudge:
    """Deterministic mock Judge provider covering all Section 16 scenarios without touching files."""

    def evaluate_candidate(
        self,
        *,
        snapshot: SelectionInputSnapshot,
        candidate: SelectionCandidateEvidence,
        scenario: str = "eligible_pass",
        eval_suffix: str = "001",
    ) -> SyntheticValidationFeedback:
        vid = f"eval-{candidate.experiment_id[:24]}-{eval_suffix}"
        if scenario == "eligible_pass":
            return make_synthetic_validation_feedback(
                snapshot=snapshot,
                candidate=candidate,
                validation_eval_id=vid,
                evaluation_status=SyntheticEvaluationStatus.COMPLETED,
                verdict=SyntheticValidationVerdict.PASS,
            )
        if scenario == "fail":
            return make_synthetic_validation_feedback(
                snapshot=snapshot,
                candidate=candidate,
                validation_eval_id=vid,
                evaluation_status=SyntheticEvaluationStatus.COMPLETED,
                verdict=SyntheticValidationVerdict.FAIL,
                eligible_indication=False,
                reason_codes=("SYNTHETIC_EMPIRICAL_GATE_FAILED",),
            )
        if scenario == "inconclusive":
            return make_synthetic_validation_feedback(
                snapshot=snapshot,
                candidate=candidate,
                validation_eval_id=vid,
                evaluation_status=SyntheticEvaluationStatus.COMPLETED,
                verdict=SyntheticValidationVerdict.INCONCLUSIVE,
                eligible_indication=False,
                reason_codes=("SYNTHETIC_CALIBRATION_INCONCLUSIVE",),
            )
        if scenario == "failed_eval":
            return make_synthetic_validation_feedback(
                snapshot=snapshot,
                candidate=candidate,
                validation_eval_id=vid,
                evaluation_status=SyntheticEvaluationStatus.FAILED,
                verdict=SyntheticValidationVerdict.PASS,
                eligible_indication=True,
                reason_codes=("SYNTHETIC_EVAL_CRASHED",),
            )
        if scenario == "interrupted_eval":
            return make_synthetic_validation_feedback(
                snapshot=snapshot,
                candidate=candidate,
                validation_eval_id=vid,
                evaluation_status=SyntheticEvaluationStatus.INTERRUPTED,
                verdict=SyntheticValidationVerdict.INCONCLUSIVE,
                eligible_indication=False,
                reason_codes=("SYNTHETIC_EVAL_INTERRUPTED",),
            )
        if scenario == "identity_mismatch":
            return make_synthetic_validation_feedback(
                snapshot=snapshot,
                candidate=candidate,
                validation_eval_id=vid,
                override_attempt=candidate.attempt + 1,
            )
        if scenario == "artifact_checksum_mismatch":
            bad = ("a" if candidate.artifact_sha256[0] != "a" else "b") + candidate.artifact_sha256[1:]
            return make_synthetic_validation_feedback(
                snapshot=snapshot,
                candidate=candidate,
                validation_eval_id=vid,
                override_artifact_sha256=bad,
            )
        if scenario == "provenance_mismatch":
            bad = ("c" if candidate.provenance_sha256[0] != "c" else "d") + candidate.provenance_sha256[1:]
            return make_synthetic_validation_feedback(
                snapshot=snapshot,
                candidate=candidate,
                validation_eval_id=vid,
                override_provenance_sha256=bad,
            )
        if scenario == "conflicting_evidence":
            return make_synthetic_validation_feedback(
                snapshot=snapshot,
                candidate=candidate,
                validation_eval_id=vid,
                evaluation_status=SyntheticEvaluationStatus.COMPLETED,
                verdict=SyntheticValidationVerdict.FAIL,
                eligible_indication=False,
                reason_codes=("CONFLICTING_MOCK_EVAL_SECOND_SUBMISSION",),
            )
        raise ValueError(f"Unsupported synthetic selection scenario: {scenario!r}")
