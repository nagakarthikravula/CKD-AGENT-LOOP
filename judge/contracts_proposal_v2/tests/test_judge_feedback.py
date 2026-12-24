"""Synthetic regression tests for provisional private JudgeFeedback contracts (Step 2.5.5).

Characterization tests document structural scope boundaries rather than
claiming trusted gate completeness, champion approval, or feedback-release
authorization.
"""

import json

import pytest
from pydantic import ValidationError

from contracts.artifact import (
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    canonical_artifact_uri,
)
from contracts.common import StrictContract
from contracts.gate_result import GateContextEntry, GateResult
from contracts.identity import (
    CandidateExecutionIdentity,
    InitialCampaignExecutionIdentity,
)
from contracts.judge_feedback import (
    InitialCampaignJudgeFeedback,
    JudgeFeedback,
    JudgeFeedbackValidationError,
    validate_initial_campaign_judge_feedback,
    validate_initial_campaign_request_feedback_binding,
    validate_judge_feedback,
    validate_request_feedback_binding,
)
from contracts.judge_request import (
    InitialCampaignJudgeRequest,
    JudgeRequest,
)
from contracts.metrics_envelope import (
    InitialCampaignJudgeMetricsEnvelope,
    JudgeMetricsEnvelope,
)


DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
DIGEST_C = "c" * 64
DIGEST_D = "d" * 64
DIGEST_E = "e" * 64
DIGEST_ALT = "f" * 64


class FeedbackBoundaryWrapper(StrictContract):
    feedback: JudgeFeedback


def make_candidate_ref(
    attempt: int = 1,
    initial: bool = False,
    campaign_id: str = "campaign-001",
    run_id: str = "run-001",
    experiment_id: str = "experiment-001",
    artifact_id: str = "artifact-001",
    artifact_sha256: str = DIGEST_A,
    provenance_sha256: str = DIGEST_B,
    split_manifest_id: str = DIGEST_C,
) -> CandidateArtifactReference:
    id_cls = InitialCampaignExecutionIdentity if initial else CandidateExecutionIdentity
    ref_cls = InitialCampaignArtifactReference if initial else CandidateArtifactReference
    identity = id_cls(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
    )
    return ref_cls(
        identity=identity,
        artifact_id=artifact_id,
        artifact_uri=canonical_artifact_uri(identity),
        artifact_sha256=artifact_sha256,
        provenance_sha256=provenance_sha256,
        split_manifest_id=split_manifest_id,
    )


def make_metrics_envelope(
    attempt: int = 1,
    initial: bool = False,
    evaluation_id: str = "eval-001",
    evaluation_protocol_version: str = "proto-v1",
    judge_policy_version: str = "policy-v1",
    **ref_overrides,
) -> JudgeMetricsEnvelope:
    cls = InitialCampaignJudgeMetricsEnvelope if initial else JudgeMetricsEnvelope
    return cls(
        schema_version="1.0.0",
        evaluation_id=evaluation_id,
        candidate_reference=make_candidate_ref(attempt=attempt, initial=initial, **ref_overrides),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        evaluation_dataset_identity=DIGEST_D,
        judge_policy_version=judge_policy_version,
        metrics_report_sha256=DIGEST_E,
    )


def make_request(
    attempt: int = 1,
    initial: bool = False,
    evaluation_id: str = "eval-001",
    evaluation_protocol_version: str = "proto-v1",
    **ref_overrides,
) -> JudgeRequest:
    cls = InitialCampaignJudgeRequest if initial else JudgeRequest
    return cls(
        schema_version="1.0.0",
        evaluation_id=evaluation_id,
        candidate_reference=make_candidate_ref(attempt=attempt, initial=initial, **ref_overrides),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        authorization_id="auth-001",
    )


def pass_gate(gate_id: str = "G01_SCHEMA", blocking: bool = True) -> GateResult:
    return GateResult(
        gate_id=gate_id,
        outcome="PASS",
        blocking=blocking,
        safe_context=(GateContextEntry(key="check_status", value="VERIFIED"),),
        evidence_reference="ev-001",
    )


def fail_gate(
    gate_id: str = "G03_ARTIFACT",
    blocking: bool = True,
    feedback_code: str = "ARTIFACT_INTEGRITY_FAILED",
) -> GateResult:
    return GateResult(
        gate_id=gate_id,
        outcome="FAIL",
        blocking=blocking,
        feedback_code=feedback_code,
    )


def inconclusive_gate(
    gate_id: str = "G04_PROVENANCE",
    blocking: bool = True,
    feedback_code: str = "PROVENANCE_INCOMPLETE",
) -> GateResult:
    return GateResult(
        gate_id=gate_id,
        outcome="INCONCLUSIVE",
        blocking=blocking,
        feedback_code=feedback_code,
    )


def valid_pass_payload(
    attempt: int = 1,
    initial: bool = False,
    eligible: bool = True,
    evaluation_id: str = "eval-001",
    evaluation_protocol_version: str = "proto-v1",
    judge_policy_version: str = "policy-v1",
    **ref_overrides,
) -> dict:
    return {
        "schema_version": "1.0.0",
        "evaluation_id": evaluation_id,
        "candidate_reference": make_candidate_ref(attempt=attempt, initial=initial, **ref_overrides),
        "evaluation_scope": "VALIDATION",
        "evaluation_protocol_version": evaluation_protocol_version,
        "judge_policy_version": judge_policy_version,
        "execution_status": "COMPLETED",
        "verdict": "PASS",
        "eligible_for_champion_selection": eligible,
        "metrics_envelope": make_metrics_envelope(
            attempt=attempt,
            initial=initial,
            evaluation_id=evaluation_id,
            evaluation_protocol_version=evaluation_protocol_version,
            judge_policy_version=judge_policy_version,
            **ref_overrides,
        ),
        "gate_results": (pass_gate("G01_SCHEMA"), pass_gate("G03_ARTIFACT")),
        "feedback_codes": ("ALL_REQUIRED_GATES_PASSED",),
        "audit_reference": "audit-001",
        "mlflow_run_id": "mlflow-run-001",
        "duration_seconds": 1.25,
    }


# ---------------------------------------------------------------------------
# A. Valid records
# ---------------------------------------------------------------------------


def test_valid_general_and_initial_pass_feedback_records():
    general = JudgeFeedback(**valid_pass_payload(attempt=3, initial=False))
    initial = InitialCampaignJudgeFeedback(**valid_pass_payload(attempt=1, initial=True))

    assert general.execution_status == "COMPLETED"
    assert general.verdict == "PASS"
    assert general.eligible_for_champion_selection is True
    assert isinstance(initial.candidate_reference, InitialCampaignArtifactReference)
    assert isinstance(initial.metrics_envelope, InitialCampaignJudgeMetricsEnvelope)


def test_valid_completed_fail_and_inconclusive_and_pass_non_eligible_records():
    fail_rec = JudgeFeedback(
        evaluation_id="eval-002",
        candidate_reference=make_candidate_ref(attempt=1),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        judge_policy_version="policy-v1",
        execution_status="COMPLETED",
        verdict="FAIL",
        eligible_for_champion_selection=False,
        metrics_envelope=None,
        gate_results=(fail_gate("G03_ARTIFACT", blocking=True, feedback_code="ARTIFACT_INTEGRITY_FAILED"),),
        feedback_codes=("ARTIFACT_INTEGRITY_FAILED",),
        audit_reference="audit-002",
    )
    assert fail_rec.verdict == "FAIL"
    assert fail_rec.metrics_envelope is None

    inc_rec = JudgeFeedback(
        evaluation_id="eval-003",
        candidate_reference=make_candidate_ref(attempt=1),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        judge_policy_version="policy-v1",
        execution_status="COMPLETED",
        verdict="INCONCLUSIVE",
        eligible_for_champion_selection=False,
        metrics_envelope=None,
        gate_results=(inconclusive_gate("G04_PROVENANCE", blocking=True),),
        feedback_codes=("PROVENANCE_INCOMPLETE",),
        audit_reference="audit-003",
    )
    assert inc_rec.verdict == "INCONCLUSIVE"

    dummy_pass = JudgeFeedback(**valid_pass_payload(attempt=1, eligible=False))
    assert dummy_pass.verdict == "PASS"
    assert dummy_pass.eligible_for_champion_selection is False


def test_valid_rejected_and_failed_execution_feedback_records():
    rejected = JudgeFeedback(
        evaluation_id="eval-004",
        candidate_reference=make_candidate_ref(attempt=1),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        judge_policy_version="policy-v1",
        execution_status="REJECTED",
        verdict="FAIL",
        eligible_for_champion_selection=False,
        metrics_envelope=None,
        gate_results=(fail_gate("G11_AUTHORIZATION", blocking=True, feedback_code="VALIDATION_NOT_AUTHORIZED"),),
        feedback_codes=("VALIDATION_NOT_AUTHORIZED",),
        audit_reference="audit-004",
    )
    assert rejected.execution_status == "REJECTED"

    failed_exec = JudgeFeedback(
        evaluation_id="eval-005",
        candidate_reference=make_candidate_ref(attempt=1),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        judge_policy_version="policy-v1",
        execution_status="FAILED",
        verdict="INCONCLUSIVE",
        eligible_for_champion_selection=False,
        metrics_envelope=None,
        gate_results=(),
        feedback_codes=("EVALUATION_FAILED",),
        audit_reference="audit-005",
    )
    assert failed_exec.execution_status == "FAILED"
    assert failed_exec.verdict == "INCONCLUSIVE"


# ---------------------------------------------------------------------------
# B. Required fields, types, and information isolation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_field",
    [
        "evaluation_id",
        "candidate_reference",
        "evaluation_scope",
        "evaluation_protocol_version",
        "judge_policy_version",
        "execution_status",
        "verdict",
        "eligible_for_champion_selection",
        "feedback_codes",
        "audit_reference",
    ],
)
def test_missing_required_fields_rejected(missing_field):
    payload = valid_pass_payload()
    del payload[missing_field]

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


@pytest.mark.parametrize("bad_version", ["2.0.0", "1.0.1", "", 1, None])
def test_unsupported_schema_versions_rejected(bad_version):
    payload = valid_pass_payload()
    payload["schema_version"] = bad_version

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


@pytest.mark.parametrize("id_field", ["evaluation_id", "evaluation_protocol_version", "judge_policy_version", "audit_reference"])
@pytest.mark.parametrize("bad_id", ["", None, 123, True, "con", "BAD-ID", "../bad", "a b"])
def test_invalid_identifiers_rejected(id_field, bad_id):
    payload = valid_pass_payload()
    payload[id_field] = bad_id

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


@pytest.mark.parametrize("bad_status", ["PENDING", "completed", "SUCCESS", "", None])
def test_invalid_execution_status_rejected(bad_status):
    payload = valid_pass_payload()
    payload["execution_status"] = bad_status

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


@pytest.mark.parametrize("bad_verdict", ["pass", "APPROVED", "REJECTED", "", None])
def test_invalid_verdict_rejected(bad_verdict):
    payload = valid_pass_payload()
    payload["verdict"] = bad_verdict

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


@pytest.mark.parametrize("bad_scope", ["FINAL", "TEST", "TRAIN", "DEVELOPMENT", "CV", "validation", "", None])
def test_prohibited_evaluation_scopes_rejected(bad_scope):
    payload = valid_pass_payload()
    payload["evaluation_scope"] = bad_scope

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


@pytest.mark.parametrize("bad_bool", [1, 0, "true", "false", None])
def test_strict_eligibility_boolean_enforced(bad_bool):
    payload = valid_pass_payload()
    payload["eligible_for_champion_selection"] = bad_bool

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


@pytest.mark.parametrize("bad_duration", [-0.01, float("nan"), float("inf"), float("-inf"), True, "1.0"])
def test_invalid_duration_values_rejected(bad_duration):
    payload = valid_pass_payload()
    payload["duration_seconds"] = bad_duration

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


@pytest.mark.parametrize(
    "prohibited_field",
    [
        "final_metrics",
        "final_test_results",
        "holdout_path",
        "dataset_path",
        "patient_ids",
        "raw_patient_data",
        "predictions",
        "probabilities",
        "target_labels",
        "model_object",
        "raw_exception",
        "traceback",
        "metric_overrides",
        "gate_thresholds",
        "override_budget",
        "allow_retry",
        "force_release",
        "release_authorized",
        "allow_final_test",
        "trusted_runtime_context",
        "unexpected_field",
    ],
)
def test_prohibited_information_isolation_and_unknown_fields_rejected(prohibited_field):
    payload = valid_pass_payload()
    payload[prohibited_field] = {"synthetic": True}

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


# ---------------------------------------------------------------------------
# C. Decision consistency
# ---------------------------------------------------------------------------


def test_pass_structural_contradictions_rejected():
    # PASS without metrics_envelope
    p1 = valid_pass_payload()
    p1["metrics_envelope"] = None
    with pytest.raises(ValidationError):
        JudgeFeedback(**p1)

    # PASS without gate_results
    p2 = valid_pass_payload()
    p2["gate_results"] = ()
    with pytest.raises(ValidationError):
        JudgeFeedback(**p2)

    # PASS without aggregate success code
    p3 = valid_pass_payload()
    p3["feedback_codes"] = ("TRACKING_FAILED",)
    with pytest.raises(ValidationError):
        JudgeFeedback(**p3)

    # PASS with contradictory failure code alongside aggregate success code
    p4 = valid_pass_payload()
    p4["feedback_codes"] = ("ALL_REQUIRED_GATES_PASSED", "PERFORMANCE_GATE_FAILED")
    with pytest.raises(ValidationError):
        JudgeFeedback(**p4)

    # PASS with blocking FAIL gate
    p5 = valid_pass_payload()
    p5["gate_results"] = (pass_gate("G01_SCHEMA"), fail_gate("G03_ARTIFACT", blocking=True))
    p5["feedback_codes"] = ("ALL_REQUIRED_GATES_PASSED", "ARTIFACT_INTEGRITY_FAILED")
    with pytest.raises(ValidationError):
        JudgeFeedback(**p5)

    # PASS with blocking INCONCLUSIVE gate
    p6 = valid_pass_payload()
    p6["gate_results"] = (pass_gate("G01_SCHEMA"), inconclusive_gate("G04_PROVENANCE", blocking=True))
    p6["feedback_codes"] = ("ALL_REQUIRED_GATES_PASSED", "PROVENANCE_INCOMPLETE")
    with pytest.raises(ValidationError):
        JudgeFeedback(**p6)

    # PASS without at least one blocking PASS gate (only non-blocking PASS gate)
    p7 = valid_pass_payload()
    p7["gate_results"] = (pass_gate("G01_SCHEMA", blocking=False),)
    with pytest.raises(ValidationError):
        JudgeFeedback(**p7)


def test_rejected_and_failed_status_contradictions_rejected():
    # REJECTED with metrics_envelope
    r1 = valid_pass_payload()
    r1["execution_status"] = "REJECTED"
    r1["verdict"] = "FAIL"
    r1["eligible_for_champion_selection"] = False
    r1["gate_results"] = (fail_gate("G11_AUTHORIZATION"),)
    r1["feedback_codes"] = ("VALIDATION_NOT_AUTHORIZED",)
    with pytest.raises(ValidationError):
        JudgeFeedback(**r1)

    # REJECTED with PASS
    r2 = valid_pass_payload()
    r2["execution_status"] = "REJECTED"
    r2["metrics_envelope"] = None
    r2["eligible_for_champion_selection"] = False
    with pytest.raises(ValidationError):
        JudgeFeedback(**r2)

    # FAILED with PASS
    f1 = valid_pass_payload()
    f1["execution_status"] = "FAILED"
    f1["eligible_for_champion_selection"] = False
    with pytest.raises(ValidationError):
        JudgeFeedback(**f1)


def test_fail_inconclusive_and_champion_eligibility_contradictions_rejected():
    # FAIL without confirmed blocking FAIL gate
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-010",
            candidate_reference=make_candidate_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="COMPLETED",
            verdict="FAIL",
            eligible_for_champion_selection=False,
            gate_results=(fail_gate("G03_ARTIFACT", blocking=False),),
            feedback_codes=("ARTIFACT_INTEGRITY_FAILED",),
            audit_reference="audit-010",
        )

    # INCONCLUSIVE hiding a blocking FAIL gate
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-011",
            candidate_reference=make_candidate_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="COMPLETED",
            verdict="INCONCLUSIVE",
            eligible_for_champion_selection=False,
            gate_results=(fail_gate("G03_ARTIFACT", blocking=True),),
            feedback_codes=("ARTIFACT_INTEGRITY_FAILED",),
            audit_reference="audit-011",
        )

    # Non-PASS champion eligibility (FAIL and INCONCLUSIVE)
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-012",
            candidate_reference=make_candidate_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="COMPLETED",
            verdict="FAIL",
            eligible_for_champion_selection=True,
            gate_results=(fail_gate("G03_ARTIFACT", blocking=True),),
            feedback_codes=("ARTIFACT_INTEGRITY_FAILED",),
            audit_reference="audit-012",
        )

    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-013",
            candidate_reference=make_candidate_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="COMPLETED",
            verdict="INCONCLUSIVE",
            eligible_for_champion_selection=True,
            gate_results=(inconclusive_gate("G04_PROVENANCE", blocking=True),),
            feedback_codes=("PROVENANCE_INCOMPLETE",),
            audit_reference="audit-013",
        )


# ---------------------------------------------------------------------------
# D. Collection consistency
# ---------------------------------------------------------------------------


def test_collection_consistency_rules_enforced():
    # Empty feedback_codes
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-020",
            candidate_reference=make_candidate_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="COMPLETED",
            verdict="INCONCLUSIVE",
            eligible_for_champion_selection=False,
            gate_results=(),
            feedback_codes=(),
            audit_reference="audit-020",
        )

    # Duplicate feedback codes
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-021",
            candidate_reference=make_candidate_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="COMPLETED",
            verdict="FAIL",
            eligible_for_champion_selection=False,
            gate_results=(fail_gate("G03_ARTIFACT"),),
            feedback_codes=("ARTIFACT_INTEGRITY_FAILED", "ARTIFACT_INTEGRITY_FAILED"),
            audit_reference="audit-021",
        )

    # Duplicate gate identifiers
    p_dup_gate = valid_pass_payload()
    p_dup_gate["gate_results"] = (pass_gate("G01_SCHEMA"), pass_gate("G01_SCHEMA"))
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_dup_gate)

    # Unknown / final terminal feedback code rejected
    for bad_code in ("UNKNOWN_CODE", "FINAL_EVALUATION_PASSED", "FINAL_EVALUATION_FAILED"):
        with pytest.raises(ValidationError):
            JudgeFeedback(
                evaluation_id="eval-022",
                candidate_reference=make_candidate_ref(),
                evaluation_scope="VALIDATION",
                evaluation_protocol_version="proto-v1",
                judge_policy_version="policy-v1",
                execution_status="FAILED",
                verdict="INCONCLUSIVE",
                eligible_for_champion_selection=False,
                gate_results=(),
                feedback_codes=(bad_code,),  # type: ignore[arg-type]
                audit_reference="audit-022",
            )

    # Missing aggregate representation of a gate feedback code
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-023",
            candidate_reference=make_candidate_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="COMPLETED",
            verdict="FAIL",
            eligible_for_champion_selection=False,
            gate_results=(fail_gate("G03_ARTIFACT", feedback_code="ARTIFACT_INTEGRITY_FAILED"),),
            feedback_codes=("DATASET_MISMATCH",),
            audit_reference="audit-023",
        )

    # Strict tuple validation (lists rejected)
    p_list = valid_pass_payload()
    p_list["gate_results"] = [pass_gate("G01_SCHEMA")]
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_list)

    # Nested gate and context corruption rejected
    bad_ctx = GateContextEntry.model_construct(key="bad_key", value="bad_val")
    bad_gate = GateResult.model_construct(
        gate_id="G01_SCHEMA",
        outcome="PASS",
        blocking=True,
        safe_context=(bad_ctx,),
    )
    p_bad_gate = valid_pass_payload()
    p_bad_gate["gate_results"] = (bad_gate,)
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_bad_gate)


# ---------------------------------------------------------------------------
# E. Metrics binding
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "env_override",
    [
        {"evaluation_id": "eval-999"},
        {"evaluation_protocol_version": "proto-v99"},
        {"judge_policy_version": "policy-v99"},
        {"campaign_id": "campaign-999"},
        {"run_id": "run-999"},
        {"experiment_id": "experiment-999"},
        {"attempt": 2},
        {"artifact_id": "artifact-999"},
        {"artifact_sha256": DIGEST_ALT},
        {"provenance_sha256": DIGEST_ALT},
        {"split_manifest_id": DIGEST_ALT},
    ],
)
def test_feedback_to_metrics_binding_rejects_each_mismatched_field(env_override):
    payload = valid_pass_payload(attempt=1, initial=False)
    env_kwargs = {"attempt": 1, "initial": False, **env_override}
    payload["metrics_envelope"] = make_metrics_envelope(**env_kwargs)

    with pytest.raises(ValidationError):
        JudgeFeedback(**payload)


def test_feedback_to_metrics_binding_rejects_schema_scope_and_uri_mismatches_at_boundary():
    fb = JudgeFeedback(**valid_pass_payload(attempt=1))

    bad_ver_env = fb.metrics_envelope.model_copy(update={"schema_version": "2.0.0"})  # type: ignore[union-attr]
    with pytest.raises(ValidationError):
        validate_judge_feedback(fb.model_copy(update={"metrics_envelope": bad_ver_env}))

    bad_scope_env = fb.metrics_envelope.model_copy(update={"evaluation_scope": "FINAL"})  # type: ignore[union-attr]
    with pytest.raises(ValidationError):
        validate_judge_feedback(fb.model_copy(update={"metrics_envelope": bad_scope_env}))

    bad_uri_ref = CandidateArtifactReference.model_construct(
        identity=fb.candidate_reference.identity,
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_002/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    bad_uri_env = fb.metrics_envelope.model_copy(update={"candidate_reference": bad_uri_ref})  # type: ignore[union-attr]
    with pytest.raises(ValidationError):
        validate_judge_feedback(fb.model_copy(update={"metrics_envelope": bad_uri_env}))


# ---------------------------------------------------------------------------
# F. Initial campaign enforcement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2, 3, 10000])
def test_general_feedback_accepts_all_general_attempts(attempt):
    fb = JudgeFeedback(**valid_pass_payload(attempt=attempt, initial=False))
    assert fb.candidate_reference.identity.attempt == attempt


@pytest.mark.parametrize("bad_attempt", [3, 10000])
def test_initial_campaign_feedback_rejects_attempts_above_2(bad_attempt):
    gen_fb = JudgeFeedback(**valid_pass_payload(attempt=bad_attempt, initial=False))

    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedback(**valid_pass_payload(attempt=bad_attempt, initial=False))
    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedback.model_validate(gen_fb)
    with pytest.raises(ValidationError):
        validate_initial_campaign_judge_feedback(gen_fb)


@pytest.mark.parametrize("attempt", [1, 2])
def test_general_to_initial_feedback_conversion(attempt):
    gen_fb = JudgeFeedback(**valid_pass_payload(attempt=attempt, initial=False))
    converted = validate_initial_campaign_judge_feedback(gen_fb)

    assert isinstance(converted, InitialCampaignJudgeFeedback)
    assert isinstance(converted.candidate_reference, InitialCampaignArtifactReference)
    assert isinstance(converted.metrics_envelope, InitialCampaignJudgeMetricsEnvelope)


def test_corrupted_specialized_feedback_rejected_at_general_and_wrapper_boundaries():
    bad_gen_ref = make_candidate_ref(attempt=3, initial=False)
    bad_gen_env = make_metrics_envelope(attempt=3, initial=False)

    corrupted_init_fb = InitialCampaignJudgeFeedback.model_construct(
        schema_version="1.0.0",
        evaluation_id="eval-001",
        candidate_reference=bad_gen_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        judge_policy_version="policy-v1",
        execution_status="COMPLETED",
        verdict="PASS",
        eligible_for_champion_selection=True,
        metrics_envelope=bad_gen_env,
        gate_results=(pass_gate("G01_SCHEMA"),),
        feedback_codes=("ALL_REQUIRED_GATES_PASSED",),
        audit_reference="audit-001",
    )

    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(corrupted_init_fb)
    with pytest.raises(ValidationError):
        FeedbackBoundaryWrapper(feedback=corrupted_init_fb)
    with pytest.raises(ValidationError):
        validate_judge_feedback(corrupted_init_fb)


# ---------------------------------------------------------------------------
# G. Request binding
# ---------------------------------------------------------------------------


def test_request_feedback_binding_accepts_exact_match_with_and_without_metrics():
    req = make_request(attempt=3, initial=False)
    fb = JudgeFeedback(**valid_pass_payload(attempt=3, initial=False))
    validate_request_feedback_binding(req, fb)

    init_req = make_request(attempt=2, initial=True)
    init_fb = InitialCampaignJudgeFeedback(**valid_pass_payload(attempt=2, initial=True))
    validate_initial_campaign_request_feedback_binding(init_req, init_fb)

    # Without metrics envelope (e.g., integrity failure)
    fail_fb = JudgeFeedback(
        evaluation_id="eval-001",
        candidate_reference=make_candidate_ref(attempt=1, initial=True),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        judge_policy_version="policy-v1",
        execution_status="COMPLETED",
        verdict="FAIL",
        eligible_for_champion_selection=False,
        metrics_envelope=None,
        gate_results=(fail_gate("G03_ARTIFACT"),),
        feedback_codes=("ARTIFACT_INTEGRITY_FAILED",),
        audit_reference="audit-001",
    )
    validate_initial_campaign_request_feedback_binding(make_request(attempt=1, initial=True), fail_fb)


@pytest.mark.parametrize(
    "override",
    [
        {"evaluation_id": "eval-999"},
        {"evaluation_protocol_version": "proto-v99"},
        {"campaign_id": "campaign-999"},
        {"run_id": "run-999"},
        {"experiment_id": "experiment-999"},
        {"attempt": 2},
        {"artifact_id": "artifact-999"},
        {"artifact_sha256": DIGEST_ALT},
        {"provenance_sha256": DIGEST_ALT},
        {"split_manifest_id": DIGEST_ALT},
    ],
)
def test_request_feedback_binding_rejects_each_mismatched_field(override):
    req = make_request(attempt=1, initial=False)
    fb_kwargs = {"attempt": 1, "initial": False, **override}
    fb = JudgeFeedback(**valid_pass_payload(**fb_kwargs))

    with pytest.raises(JudgeFeedbackValidationError) as exc_info:
        validate_request_feedback_binding(req, fb)
    assert "eval-999" not in str(exc_info.value)
    assert DIGEST_ALT not in str(exc_info.value)


def test_request_feedback_binding_enforces_initial_bounds_on_both_inputs_and_rejects_non_models():
    req_3 = make_request(attempt=3, initial=False)
    fb_3 = JudgeFeedback(**valid_pass_payload(attempt=3, initial=False))

    with pytest.raises(ValidationError):
        validate_initial_campaign_request_feedback_binding(req_3, fb_3)

    req_1 = make_request(attempt=1, initial=True)
    with pytest.raises(ValidationError):
        validate_initial_campaign_request_feedback_binding(req_1, fb_3)

    fb_1 = InitialCampaignJudgeFeedback(**valid_pass_payload(attempt=1, initial=True))
    with pytest.raises(ValidationError):
        validate_initial_campaign_request_feedback_binding(req_3, fb_1)

    with pytest.raises(JudgeFeedbackValidationError):
        validate_request_feedback_binding({}, fb_1)  # type: ignore[arg-type]
    with pytest.raises(JudgeFeedbackValidationError):
        validate_request_feedback_binding(req_1, None)  # type: ignore[arg-type]
    with pytest.raises(JudgeFeedbackValidationError):
        validate_initial_campaign_request_feedback_binding({}, fb_1)  # type: ignore[arg-type]
    with pytest.raises(JudgeFeedbackValidationError):
        validate_initial_campaign_request_feedback_binding(req_1, {})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# H. Immutability, boundary revalidation, and serialization
# ---------------------------------------------------------------------------


def test_immutability_and_boundary_revalidation():
    fb = JudgeFeedback(**valid_pass_payload(attempt=1))

    with pytest.raises(ValidationError):
        fb.verdict = "FAIL"
    with pytest.raises(ValidationError):
        fb.candidate_reference.artifact_id = "artifact-002"
    with pytest.raises(ValidationError):
        fb.gate_results[0].safe_context[0].value = "MISSING"
    with pytest.raises(AttributeError):
        fb.gate_results.append(pass_gate("G02_LINEAGE"))  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        fb.feedback_codes.append("TRACKING_FAILED")  # type: ignore[attr-defined]

    corrupted = JudgeFeedback.model_construct(**valid_pass_payload(attempt=1))
    copied_bad = fb.model_copy(update={"verdict": "FAIL"})
    with pytest.raises(ValidationError):
        validate_judge_feedback(copied_bad)

    assert validate_judge_feedback(corrupted) == fb


def test_json_round_trips_and_initial_policy_rejection_after_deserialization():
    gen_fb = JudgeFeedback(**valid_pass_payload(attempt=3, initial=False))
    gen_json = gen_fb.model_dump_json()
    assert JudgeFeedback.model_validate_json(gen_json) == gen_fb

    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedback.model_validate_json(gen_json)

    init_fb = InitialCampaignJudgeFeedback(**valid_pass_payload(attempt=2, initial=True))
    init_json = init_fb.model_dump_json()
    init_rt = InitialCampaignJudgeFeedback.model_validate_json(init_json)
    assert init_rt == init_fb
    assert isinstance(init_rt, InitialCampaignJudgeFeedback)


# ---------------------------------------------------------------------------
# I. Characterization tests (structural validity != runtime governance)
# ---------------------------------------------------------------------------


def test_characterization_structural_pass_does_not_prove_gate_completeness_or_final_approval():
    """Characterization: PASS with a single blocking gate is structurally valid without trusted policy."""
    minimal_pass = valid_pass_payload(attempt=1, initial=True)
    minimal_pass["gate_results"] = (pass_gate("G01_SCHEMA", blocking=True),)
    validated = validate_initial_campaign_judge_feedback(JudgeFeedback(**minimal_pass))

    assert validated.verdict == "PASS"
    assert validated.evaluation_scope == "VALIDATION"


def test_characterization_eligibility_true_does_not_prove_actual_champion_eligibility():
    """Characterization: eligible_for_champion_selection=True does not verify dummy exclusion or registry."""
    fb = validate_judge_feedback(JudgeFeedback(**valid_pass_payload(attempt=1, eligible=True)))
    assert fb.eligible_for_champion_selection is True


def test_characterization_serialization_and_ids_do_not_authorize_release_or_prove_integrity():
    """Characterization: JSON serialization, audit_reference, and digests are unverified syntactically."""
    fb = validate_judge_feedback(JudgeFeedback(**valid_pass_payload(attempt=1)))
    serialized = fb.model_dump_json()

    assert "audit-001" in serialized
    assert fb.metrics_envelope is not None
    assert fb.metrics_envelope.metrics_report_sha256 == DIGEST_E
