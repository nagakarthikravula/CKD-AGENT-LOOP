"""Regression and adversarial tests for provisional Agent-facing Judge gateway contracts."""

import json

import pytest
from pydantic import ValidationError

from contracts.artifact import (
    ArtifactIdentityBindingError,
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    canonical_artifact_uri,
)
from contracts.common import SCHEMA_VERSION
from contracts.gate_result import GateResult
from contracts.identity import (
    CandidateExecutionIdentity,
    InitialCampaignExecutionIdentity,
)
from contracts.judge_feedback import (
    InitialCampaignJudgeFeedback,
    JudgeFeedback,
)
from contracts.judge_gateway import (
    InitialCampaignJudgeEvaluationAcknowledgement,
    InitialCampaignJudgeFeedbackRetrievalRequest,
    InitialCampaignJudgeFeedbackRetrievalResult,
    InitialCampaignReleasedValidationFeedback,
    JudgeEvaluationAcknowledgement,
    JudgeFeedbackRetrievalRequest,
    JudgeFeedbackRetrievalResult,
    JudgeGatewayValidationError,
    ReleasedValidationFeedback,
    validate_evaluation_acknowledgement,
    validate_feedback_retrieval_request,
    validate_feedback_retrieval_result,
    validate_initial_campaign_evaluation_acknowledgement,
    validate_initial_campaign_feedback_retrieval_request,
    validate_initial_campaign_feedback_retrieval_result,
    validate_initial_campaign_private_released_feedback_binding,
    validate_initial_campaign_released_validation_feedback,
    validate_initial_campaign_request_acknowledgement_binding,
    validate_initial_campaign_retrieval_request_result_binding,
    validate_private_released_feedback_binding,
    validate_released_validation_feedback,
    validate_request_acknowledgement_binding,
    validate_retrieval_request_result_binding,
)
from contracts.judge_request import (
    InitialCampaignJudgeRequest,
    JudgeRequest,
)
from contracts.metrics_envelope import (
    InitialCampaignJudgeMetricsEnvelope,
    JudgeMetricsEnvelope,
)


SYNTHETIC_SHA_A = "a" * 64
SYNTHETIC_SHA_B = "b" * 64
SYNTHETIC_SHA_C = "c" * 64
SYNTHETIC_SHA_D = "d" * 64
SYNTHETIC_SHA_E = "e" * 64
SYNTHETIC_SHA_F = "f" * 64
SYNTHETIC_SHA_1 = "1" * 64
SYNTHETIC_SHA_2 = "2" * 64


def _make_identity(
    *,
    campaign_id: str = "camp_synth_01",
    run_id: str = "run_synth_01",
    experiment_id: str = "exp_synth_01",
    attempt: int = 1,
    initial: bool = False,
) -> CandidateExecutionIdentity:
    cls = (
        InitialCampaignExecutionIdentity
        if initial
        else CandidateExecutionIdentity
    )
    return cls(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
    )


def _make_reference(
    *,
    campaign_id: str = "camp_synth_01",
    run_id: str = "run_synth_01",
    experiment_id: str = "exp_synth_01",
    attempt: int = 1,
    artifact_id: str = "art_synth_01",
    artifact_sha256: str = SYNTHETIC_SHA_A,
    provenance_sha256: str = SYNTHETIC_SHA_B,
    split_manifest_id: str = SYNTHETIC_SHA_C,
    initial: bool = False,
) -> CandidateArtifactReference:
    identity = _make_identity(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
        initial=initial,
    )
    cls = (
        InitialCampaignArtifactReference
        if initial
        else CandidateArtifactReference
    )
    return cls(
        identity=identity,
        artifact_id=artifact_id,
        artifact_uri=canonical_artifact_uri(identity),
        artifact_sha256=artifact_sha256,
        provenance_sha256=provenance_sha256,
        split_manifest_id=split_manifest_id,
    )


def _make_judge_request(
    *,
    evaluation_id: str = "eval_synth_01",
    evaluation_protocol_version: str = "proto_v1",
    authorization_id: str = "auth_synth_01",
    attempt: int = 1,
    initial: bool = False,
    **ref_kwargs: object,
) -> JudgeRequest:
    ref = _make_reference(attempt=attempt, initial=initial, **ref_kwargs)
    cls = InitialCampaignJudgeRequest if initial else JudgeRequest
    return cls(
        schema_version=SCHEMA_VERSION,
        evaluation_id=evaluation_id,
        candidate_reference=ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        authorization_id=authorization_id,
    )


def _make_acknowledgement(
    *,
    evaluation_id: str = "eval_synth_01",
    evaluation_protocol_version: str = "proto_v1",
    acknowledgement_status: str = "ACCEPTED",
    audit_reference: str = "audit_synth_01",
    attempt: int = 1,
    initial: bool = False,
    **ref_kwargs: object,
) -> JudgeEvaluationAcknowledgement:
    ref = _make_reference(attempt=attempt, initial=initial, **ref_kwargs)
    cls = (
        InitialCampaignJudgeEvaluationAcknowledgement
        if initial
        else JudgeEvaluationAcknowledgement
    )
    return cls(
        schema_version=SCHEMA_VERSION,
        evaluation_id=evaluation_id,
        candidate_reference=ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        acknowledgement_status=acknowledgement_status,
        audit_reference=audit_reference,
    )


def _make_retrieval_request(
    *,
    evaluation_id: str = "eval_synth_01",
    evaluation_protocol_version: str = "proto_v1",
    authorization_id: str = "auth_retrieve_01",
    attempt: int = 1,
    initial: bool = False,
    **ref_kwargs: object,
) -> JudgeFeedbackRetrievalRequest:
    ref = _make_reference(attempt=attempt, initial=initial, **ref_kwargs)
    cls = (
        InitialCampaignJudgeFeedbackRetrievalRequest
        if initial
        else JudgeFeedbackRetrievalRequest
    )
    return cls(
        schema_version=SCHEMA_VERSION,
        evaluation_id=evaluation_id,
        candidate_reference=ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        authorization_id=authorization_id,
    )


def _make_released_feedback(
    *,
    evaluation_id: str = "eval_synth_01",
    evaluation_protocol_version: str = "proto_v1",
    judge_policy_version: str = "policy_v1",
    execution_status: str = "COMPLETED",
    verdict: str = "PASS",
    eligible_for_champion_selection: bool = True,
    audit_reference: str = "audit_synth_01",
    attempt: int = 1,
    initial: bool = False,
    **ref_kwargs: object,
) -> ReleasedValidationFeedback:
    ref = _make_reference(attempt=attempt, initial=initial, **ref_kwargs)
    cls = (
        InitialCampaignReleasedValidationFeedback
        if initial
        else ReleasedValidationFeedback
    )
    return cls(
        schema_version=SCHEMA_VERSION,
        evaluation_id=evaluation_id,
        candidate_reference=ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        judge_policy_version=judge_policy_version,
        execution_status=execution_status,
        verdict=verdict,
        eligible_for_champion_selection=eligible_for_champion_selection,
        audit_reference=audit_reference,
    )


def _make_retrieval_result(
    *,
    evaluation_id: str = "eval_synth_01",
    evaluation_protocol_version: str = "proto_v1",
    retrieval_status: str = "RELEASED",
    released_feedback: ReleasedValidationFeedback | None = None,
    include_default_released: bool = True,
    audit_reference: str = "audit_synth_01",
    attempt: int = 1,
    initial: bool = False,
    judge_policy_version: str = "policy_v1",
    execution_status: str = "COMPLETED",
    verdict: str = "PASS",
    eligible_for_champion_selection: bool = True,
    **ref_kwargs: object,
) -> JudgeFeedbackRetrievalResult:
    ref = _make_reference(attempt=attempt, initial=initial, **ref_kwargs)
    if (
        retrieval_status == "RELEASED"
        and released_feedback is None
        and include_default_released
    ):
        released_feedback = _make_released_feedback(
            evaluation_id=evaluation_id,
            evaluation_protocol_version=evaluation_protocol_version,
            judge_policy_version=judge_policy_version,
            execution_status=execution_status,
            verdict=verdict,
            eligible_for_champion_selection=eligible_for_champion_selection,
            audit_reference=audit_reference,
            attempt=attempt,
            initial=initial,
            **ref_kwargs,
        )
    cls = (
        InitialCampaignJudgeFeedbackRetrievalResult
        if initial
        else JudgeFeedbackRetrievalResult
    )
    return cls(
        schema_version=SCHEMA_VERSION,
        evaluation_id=evaluation_id,
        candidate_reference=ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        retrieval_status=retrieval_status,
        released_feedback=released_feedback,
        audit_reference=audit_reference,
    )


def _make_private_feedback(
    *,
    evaluation_id: str = "eval_synth_01",
    evaluation_protocol_version: str = "proto_v1",
    judge_policy_version: str = "policy_v1",
    execution_status: str = "COMPLETED",
    verdict: str = "PASS",
    eligible_for_champion_selection: bool = True,
    audit_reference: str = "audit_synth_01",
    attempt: int = 1,
    initial: bool = False,
    **ref_kwargs: object,
) -> JudgeFeedback:
    ref = _make_reference(attempt=attempt, initial=initial, **ref_kwargs)
    env_cls = (
        InitialCampaignJudgeMetricsEnvelope
        if initial
        else JudgeMetricsEnvelope
    )
    metrics_envelope = (
        None
        if execution_status == "REJECTED"
        else env_cls(
            schema_version=SCHEMA_VERSION,
            evaluation_id=evaluation_id,
            candidate_reference=ref,
            evaluation_scope="VALIDATION",
            evaluation_protocol_version=evaluation_protocol_version,
            evaluation_dataset_identity=SYNTHETIC_SHA_D,
            judge_policy_version=judge_policy_version,
            metrics_report_sha256=SYNTHETIC_SHA_E,
        )
    )
    if verdict == "PASS":
        gate_results = (
            GateResult(
                gate_id="G01_SCHEMA",
                outcome="PASS",
                blocking=True,
                feedback_code=None,
            ),
        )
        feedback_codes = ("ALL_REQUIRED_GATES_PASSED",)
    elif verdict == "FAIL":
        gate_results = (
            GateResult(
                gate_id="G12_LEAKAGE",
                outcome="FAIL",
                blocking=True,
                feedback_code="LEAKAGE_DETECTED",
            ),
        )
        feedback_codes = ("LEAKAGE_DETECTED",)
    else:
        gate_results = (
            GateResult(
                gate_id="G12_LEAKAGE",
                outcome="INCONCLUSIVE",
                blocking=True,
                feedback_code="LEAKAGE_EVIDENCE_INCOMPLETE",
            ),
        )
        feedback_codes = ("LEAKAGE_EVIDENCE_INCOMPLETE",)

    fb_cls = InitialCampaignJudgeFeedback if initial else JudgeFeedback
    return fb_cls(
        schema_version=SCHEMA_VERSION,
        evaluation_id=evaluation_id,
        candidate_reference=ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        judge_policy_version=judge_policy_version,
        execution_status=execution_status,
        verdict=verdict,
        eligible_for_champion_selection=eligible_for_champion_selection,
        metrics_envelope=metrics_envelope,
        gate_results=gate_results,
        feedback_codes=feedback_codes,
        audit_reference=audit_reference,
    )


# ---------------------------------------------------------------------------
# Category A — Valid evaluation acknowledgement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ack_status",
    ["ACCEPTED", "PENDING", "REJECTED", "RECONCILIATION_REQUIRED"],
)
def test_category_a_valid_acknowledgement_all_statuses_and_json_roundtrip(
    ack_status: str,
) -> None:
    """All valid acknowledgement_status values round-trip cleanly and revalidate."""
    ack = _make_acknowledgement(acknowledgement_status=ack_status)
    assert ack.schema_version == "1.0.0"
    assert ack.evaluation_scope == "VALIDATION"
    assert ack.acknowledgement_status == ack_status

    revalidated = validate_evaluation_acknowledgement(ack)
    assert revalidated == ack

    payload = ack.model_dump_json()
    restored = JudgeEvaluationAcknowledgement.model_validate_json(payload)
    assert restored == ack


def test_category_a_acknowledgement_schema_version_default_and_frozen() -> None:
    """schema_version defaults to 1.0.0 and instance attributes are immutable."""
    ref = _make_reference()
    ack = JudgeEvaluationAcknowledgement(
        evaluation_id="eval_default_01",
        candidate_reference=ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto_v1",
        acknowledgement_status="ACCEPTED",
        audit_reference="audit_default_01",
    )
    assert ack.schema_version == "1.0.0"

    with pytest.raises(ValidationError):
        ack.acknowledgement_status = "PENDING"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Category B — Invalid evaluation acknowledgement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_status",
    ["APPROVED", "COMPLETED", "RELEASED", "accepted", "", None, 1],
)
def test_category_b_rejects_unknown_acknowledgement_status(bad_status: object) -> None:
    """Unknown or invalid acknowledgement_status values are rejected."""
    ref = _make_reference()
    with pytest.raises(ValidationError):
        JudgeEvaluationAcknowledgement(
            schema_version=SCHEMA_VERSION,
            evaluation_id="eval_synth_01",
            candidate_reference=ref,
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto_v1",
            acknowledgement_status=bad_status,  # type: ignore[arg-type]
            audit_reference="audit_synth_01",
        )


@pytest.mark.parametrize("bad_version", ["2.0.0", "1.0", "", "v1.0.0", 100])
def test_category_b_rejects_invalid_acknowledgement_schema_version(
    bad_version: object,
) -> None:
    """Unsupported or non-string schema_version values are rejected."""
    ref = _make_reference()
    with pytest.raises(ValidationError):
        JudgeEvaluationAcknowledgement(
            schema_version=bad_version,  # type: ignore[arg-type]
            evaluation_id="eval_synth_01",
            candidate_reference=ref,
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto_v1",
            acknowledgement_status="ACCEPTED",
            audit_reference="audit_synth_01",
        )


@pytest.mark.parametrize(
    "missing_field",
    [
        "evaluation_id",
        "candidate_reference",
        "evaluation_scope",
        "evaluation_protocol_version",
        "acknowledgement_status",
        "audit_reference",
    ],
)
def test_category_b_rejects_missing_required_acknowledgement_fields(
    missing_field: str,
) -> None:
    """Every required field on JudgeEvaluationAcknowledgement is enforced."""
    payload = _make_acknowledgement().model_dump()
    del payload[missing_field]
    with pytest.raises(ValidationError):
        JudgeEvaluationAcknowledgement.model_validate(payload)


@pytest.mark.parametrize("bad_scope", ["FINAL", "TEST", "TRAIN", "validation", ""])
def test_category_b_rejects_non_validation_scope_on_acknowledgement(
    bad_scope: str,
) -> None:
    """Only VALIDATION evaluation_scope is permitted on acknowledgement."""
    payload = _make_acknowledgement().model_dump()
    payload["evaluation_scope"] = bad_scope
    with pytest.raises(ValidationError):
        JudgeEvaluationAcknowledgement.model_validate(payload)


@pytest.mark.parametrize(
    ("extra_field", "extra_value"),
    [
        ("verdict", "PASS"),
        ("execution_status", "COMPLETED"),
        ("eligible_for_champion_selection", True),
        ("metrics_envelope", {}),
        ("gate_results", []),
        ("feedback_codes", ["ALL_REQUIRED_GATES_PASSED"]),
        ("released_feedback", None),
        ("retrieval_status", "RELEASED"),
        ("dataset_fingerprint", SYNTHETIC_SHA_D),
        ("evaluation_dataset_identity", SYNTHETIC_SHA_D),
        ("metrics_report_sha256", SYNTHETIC_SHA_E),
        ("judge_policy_version", "policy_v1"),
        ("mlflow_run_id", "mlflow_01"),
        ("duration_seconds", 12.5),
        ("raw_exception", "ValueError: trace"),
        ("traceback", "Traceback ..."),
        ("stdout", "logs"),
        ("stderr", "errs"),
    ],
)
def test_category_b_rejects_prohibited_feedback_and_internal_fields_on_acknowledgement(
    extra_field: str,
    extra_value: object,
) -> None:
    """Prohibited empirical feedback and internal runtime fields are forbidden."""
    payload = _make_acknowledgement().model_dump()
    payload[extra_field] = extra_value
    with pytest.raises(ValidationError):
        JudgeEvaluationAcknowledgement.model_validate(payload)


def test_category_b_rejects_corrupted_nested_reference_and_non_model_input() -> None:
    """Corrupted nested candidate_reference fails revalidation and wrong types fail closed."""
    bad_identity = CandidateExecutionIdentity.model_construct(
        campaign_id="con",
        run_id="run_synth_01",
        experiment_id="exp_synth_01",
        attempt=1,
    )
    bad_ref = CandidateArtifactReference.model_construct(
        identity=bad_identity,
        artifact_id="art_synth_01",
        artifact_uri="camp_synth_01/exp_synth_01/attempt_001/pipeline.joblib",
        artifact_sha256=SYNTHETIC_SHA_A,
        provenance_sha256=SYNTHETIC_SHA_B,
        split_manifest_id=SYNTHETIC_SHA_C,
    )
    bad_ack = JudgeEvaluationAcknowledgement.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id="eval_synth_01",
        candidate_reference=bad_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto_v1",
        acknowledgement_status="ACCEPTED",
        audit_reference="audit_synth_01",
    )
    with pytest.raises((ValidationError, ArtifactIdentityBindingError)):
        validate_evaluation_acknowledgement(bad_ack)

    secret_marker = "sk-ack-secret-marker"
    with pytest.raises(JudgeGatewayValidationError) as exc_info:
        validate_evaluation_acknowledgement({"secret": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Category C — Feedback retrieval request
# ---------------------------------------------------------------------------


def test_category_c_valid_retrieval_request_and_roundtrip() -> None:
    """Valid JudgeFeedbackRetrievalRequest validates, revalidates, and round-trips."""
    req = _make_retrieval_request(authorization_id="opaque_auth_ref_01")
    assert req.authorization_id == "opaque_auth_ref_01"
    assert req.evaluation_scope == "VALIDATION"

    assert validate_feedback_retrieval_request(req) == req
    restored = JudgeFeedbackRetrievalRequest.model_validate_json(
        req.model_dump_json()
    )
    assert restored == req

    with pytest.raises(ValidationError):
        req.authorization_id = "other_auth"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    [
        ("evaluation_id", "INVALID_UPPER"),
        ("evaluation_protocol_version", "nul"),
        ("authorization_id", ""),
        ("authorization_id", "auth with spaces"),
        ("authorization_id", "CON"),
        ("evaluation_scope", "FINAL"),
        ("schema_version", "2.0.0"),
    ],
)
def test_category_c_rejects_invalid_retrieval_request_fields(
    field_name: str,
    bad_value: object,
) -> None:
    """Invalid field formats and disallowed scope are rejected on retrieval request."""
    payload = _make_retrieval_request().model_dump()
    payload[field_name] = bad_value
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalRequest.model_validate(payload)


def test_category_c_rejects_missing_authorization_id() -> None:
    """Missing authorization_id is rejected on retrieval request."""
    payload = _make_retrieval_request().model_dump()
    del payload["authorization_id"]
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalRequest.model_validate(payload)


@pytest.mark.parametrize(
    ("extra_field", "extra_value"),
    [
        ("optimization_closed", True),
        ("release_authorized", True),
        ("allow_feedback", True),
        ("force_release", True),
        ("override_policy", True),
        ("allow_final_test", True),
        ("ignore_budget", True),
        ("is_authorized", True),
        ("artifact_path", "/tmp/pipeline.joblib"),
        ("raw_path", "C:\\data\\secret.csv"),
        ("dataset_path", "data/final.parquet"),
        ("raw_data", [0.1, 0.9]),
        ("metrics", {"roc_auc": 0.99}),
        ("token", "bearer_raw_secret"),
        ("secret", "raw_secret_value"),
        ("api_key", "raw_api_key"),
        ("credentials", {"user": "agent"}),
    ],
)
def test_category_c_rejects_prohibited_authority_flags_and_raw_payloads(
    extra_field: str,
    extra_value: object,
) -> None:
    """Caller-supplied authority/bypass flags and raw paths/data/credentials fail closed."""
    payload = _make_retrieval_request().model_dump()
    payload[extra_field] = extra_value
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalRequest.model_validate(payload)


def test_category_c_rejects_non_model_retrieval_request_input() -> None:
    """Non-model input to validate_feedback_retrieval_request raises JudgeGatewayValidationError."""
    secret_marker = "secret-retrieval-req-leak"
    with pytest.raises(JudgeGatewayValidationError) as exc_info:
        validate_feedback_retrieval_request({"raw": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Category D — Released validation feedback projection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("execution_status", "verdict", "eligible"),
    [
        ("COMPLETED", "PASS", True),
        ("COMPLETED", "PASS", False),
        ("COMPLETED", "FAIL", False),
        ("COMPLETED", "INCONCLUSIVE", False),
        ("REJECTED", "FAIL", False),
        ("REJECTED", "INCONCLUSIVE", False),
        ("FAILED", "FAIL", False),
        ("FAILED", "INCONCLUSIVE", False),
    ],
)
def test_category_d_valid_released_decision_combinations(
    execution_status: str,
    verdict: str,
    eligible: bool,
) -> None:
    """All consistent execution_status/verdict/eligibility combinations are accepted."""
    released = _make_released_feedback(
        execution_status=execution_status,
        verdict=verdict,
        eligible_for_champion_selection=eligible,
    )
    assert released.execution_status == execution_status
    assert released.verdict == verdict
    assert released.eligible_for_champion_selection is eligible
    assert validate_released_validation_feedback(released) == released

    restored = ReleasedValidationFeedback.model_validate_json(
        released.model_dump_json()
    )
    assert restored == released


@pytest.mark.parametrize(
    ("execution_status", "verdict", "eligible"),
    [
        ("REJECTED", "PASS", False),
        ("REJECTED", "PASS", True),
        ("REJECTED", "FAIL", True),
        ("REJECTED", "INCONCLUSIVE", True),
        ("FAILED", "PASS", False),
        ("FAILED", "PASS", True),
        ("FAILED", "FAIL", True),
        ("FAILED", "INCONCLUSIVE", True),
        ("COMPLETED", "FAIL", True),
        ("COMPLETED", "INCONCLUSIVE", True),
    ],
)
def test_category_d_rejects_inconsistent_released_decision_combinations(
    execution_status: str,
    verdict: str,
    eligible: bool,
) -> None:
    """Inconsistent execution_status, verdict, and champion eligibility are rejected."""
    with pytest.raises(ValidationError):
        _make_released_feedback(
            execution_status=execution_status,
            verdict=verdict,
            eligible_for_champion_selection=eligible,
        )


@pytest.mark.parametrize("bad_bool", ["true", "false", 1, 0, None])
def test_category_d_rejects_non_bool_champion_eligibility(bad_bool: object) -> None:
    """eligible_for_champion_selection enforces StrictBool with zero coercion."""
    payload = _make_released_feedback().model_dump()
    payload["eligible_for_champion_selection"] = bad_bool
    with pytest.raises(ValidationError):
        ReleasedValidationFeedback.model_validate(payload)


@pytest.mark.parametrize(
    ("extra_field", "extra_value"),
    [
        ("gate_results", []),
        ("feedback_codes", ["ALL_REQUIRED_GATES_PASSED"]),
        ("metrics_envelope", None),
        ("metrics_report_sha256", SYNTHETIC_SHA_E),
        ("evaluation_dataset_identity", SYNTHETIC_SHA_D),
        ("mlflow_run_id", "mlflow_01"),
        ("duration_seconds", 4.2),
        ("fold_metrics", [{"fold": 0, "auroc": 0.9}]),
        ("fold_scores", [0.9, 0.91]),
        ("raw_metrics", {"roc_auc": 0.91}),
        ("dataset_fingerprint", SYNTHETIC_SHA_F),
        ("per_sample_predictions", [0.1, 0.8]),
        ("calibration_curve", {"bins": [0.1, 0.9]}),
        ("confusion_matrix", [[10, 1], [2, 12]]),
        ("threshold_sweep", {"0.5": 0.9}),
        ("gate_diagnostics", {"leakage": "ok"}),
        ("raw_exception", "RuntimeError"),
        ("traceback", "Traceback line 1"),
        ("artifact_path", "artifacts/model.joblib"),
    ],
)
def test_category_d_rejects_prohibited_private_fields_on_released_projection(
    extra_field: str,
    extra_value: object,
) -> None:
    """Private diagnostics, gate results, feedback codes, and metrics cannot leak into released projection."""
    payload = _make_released_feedback().model_dump()
    payload[extra_field] = extra_value
    with pytest.raises(ValidationError):
        ReleasedValidationFeedback.model_validate(payload)


def test_category_d_rejects_non_model_and_enforces_immutability() -> None:
    """ReleasedValidationFeedback is frozen and revalidation rejects wrong types."""
    released = _make_released_feedback()
    with pytest.raises(ValidationError):
        released.verdict = "FAIL"  # type: ignore[misc]

    with pytest.raises(JudgeGatewayValidationError):
        validate_released_validation_feedback({"verdict": "PASS"})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Category E — Feedback retrieval result
# ---------------------------------------------------------------------------


def test_category_e_valid_released_result_and_roundtrip() -> None:
    """RELEASED retrieval result requires consistent released_feedback and round-trips."""
    result = _make_retrieval_result(
        retrieval_status="RELEASED",
        verdict="PASS",
        eligible_for_champion_selection=False,
    )
    assert result.released_feedback is not None
    assert validate_feedback_retrieval_result(result) == result

    restored = JudgeFeedbackRetrievalResult.model_validate_json(
        result.model_dump_json()
    )
    assert restored == result


@pytest.mark.parametrize(
    "status",
    ["PENDING", "WITHHELD", "REJECTED", "RECONCILIATION_REQUIRED"],
)
def test_category_e_valid_unreleased_results_require_null_projection(
    status: str,
) -> None:
    """All non-RELEASED retrieval statuses validate cleanly when released_feedback is None."""
    result = _make_retrieval_result(retrieval_status=status)
    assert result.released_feedback is None
    assert validate_feedback_retrieval_result(result) == result

    restored = JudgeFeedbackRetrievalResult.model_validate_json(
        result.model_dump_json()
    )
    assert restored == result
    assert restored.released_feedback is None


def test_category_e_rejects_released_status_with_null_projection() -> None:
    """RELEASED retrieval_status without released_feedback is rejected."""
    with pytest.raises(ValidationError):
        _make_retrieval_result(
            retrieval_status="RELEASED",
            include_default_released=False,
        )


@pytest.mark.parametrize(
    "status",
    ["PENDING", "WITHHELD", "REJECTED", "RECONCILIATION_REQUIRED"],
)
def test_category_e_rejects_non_released_status_with_released_projection(
    status: str,
) -> None:
    """Non-RELEASED statuses must never include a released_feedback payload."""
    released = _make_released_feedback()
    with pytest.raises(ValidationError):
        _make_retrieval_result(
            retrieval_status=status,
            released_feedback=released,
        )


@pytest.mark.parametrize(
    "bad_status",
    ["AUTHORIZED", "APPROVED", "COMPLETED", "released", "", None],
)
def test_category_e_rejects_unknown_retrieval_status(bad_status: object) -> None:
    """Unknown retrieval_status values are rejected."""
    payload = _make_retrieval_result(retrieval_status="PENDING").model_dump()
    payload["retrieval_status"] = bad_status
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult.model_validate(payload)


@pytest.mark.parametrize(
    "mismatch_overrides",
    [
        {"evaluation_id": "eval_other_99"},
        {"evaluation_protocol_version": "proto_v99"},
        {"campaign_id": "camp_other_99"},
        {"run_id": "run_other_99"},
        {"experiment_id": "exp_other_99"},
        {"attempt": 2},
        {"artifact_id": "art_other_99"},
        {"artifact_sha256": SYNTHETIC_SHA_1},
        {"provenance_sha256": SYNTHETIC_SHA_2},
        {"split_manifest_id": SYNTHETIC_SHA_F},
    ],
)
def test_category_e_rejects_released_result_with_mismatched_projection_fields(
    mismatch_overrides: dict[str, object],
) -> None:
    """RELEASED result rejects released_feedback with any mismatched envelope/candidate field."""
    mismatched_released = _make_released_feedback(**mismatch_overrides)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        _make_retrieval_result(
            retrieval_status="RELEASED",
            released_feedback=mismatched_released,
        )


def test_category_e_rejects_mismatched_schema_version_or_scope_or_uri_on_released_result() -> None:
    """Bypassed schema_version, evaluation_scope, or artifact_uri mismatches fail result validation."""
    result = _make_retrieval_result(retrieval_status="RELEASED")
    assert result.released_feedback is not None

    bad_schema_released = result.released_feedback.model_copy(
        update={"schema_version": "2.0.0"}
    )
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult(
            schema_version=SCHEMA_VERSION,
            evaluation_id=result.evaluation_id,
            candidate_reference=result.candidate_reference,
            evaluation_scope="VALIDATION",
            evaluation_protocol_version=result.evaluation_protocol_version,
            retrieval_status="RELEASED",
            released_feedback=bad_schema_released,
            audit_reference=result.audit_reference,
        )

    bad_scope_released = ReleasedValidationFeedback.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id=result.evaluation_id,
        candidate_reference=result.candidate_reference,
        evaluation_scope="FINAL",
        evaluation_protocol_version=result.evaluation_protocol_version,
        judge_policy_version="policy_v1",
        execution_status="COMPLETED",
        verdict="PASS",
        eligible_for_champion_selection=True,
        audit_reference=result.audit_reference,
    )
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult(
            schema_version=SCHEMA_VERSION,
            evaluation_id=result.evaluation_id,
            candidate_reference=result.candidate_reference,
            evaluation_scope="VALIDATION",
            evaluation_protocol_version=result.evaluation_protocol_version,
            retrieval_status="RELEASED",
            released_feedback=bad_scope_released,
            audit_reference=result.audit_reference,
        )

    bad_uri_ref = result.released_feedback.candidate_reference.model_copy(
        update={"artifact_uri": "camp_synth_01/exp_synth_01/attempt_999/pipeline.joblib"}
    )
    bad_uri_released = result.released_feedback.model_copy(
        update={"candidate_reference": bad_uri_ref}
    )
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult(
            schema_version=SCHEMA_VERSION,
            evaluation_id=result.evaluation_id,
            candidate_reference=result.candidate_reference,
            evaluation_scope="VALIDATION",
            evaluation_protocol_version=result.evaluation_protocol_version,
            retrieval_status="RELEASED",
            released_feedback=bad_uri_released,
            audit_reference=result.audit_reference,
        )


def test_category_e_rejects_private_judge_feedback_as_released_feedback() -> None:
    """Private JudgeFeedback object cannot be substituted as released_feedback."""
    private_fb = _make_private_feedback()
    with pytest.raises(ValidationError):
        _make_retrieval_result(
            retrieval_status="RELEASED",
            released_feedback=private_fb,  # type: ignore[arg-type]
        )

    with pytest.raises(ValidationError):
        payload = _make_retrieval_result(retrieval_status="PENDING").model_dump()
        payload["retrieval_status"] = "RELEASED"
        payload["released_feedback"] = private_fb.model_dump()
        JudgeFeedbackRetrievalResult.model_validate(payload)

    with pytest.raises(JudgeGatewayValidationError):
        validate_feedback_retrieval_result({"status": "RELEASED"})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Category F — Binding boundaries
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ack_status",
    ["ACCEPTED", "PENDING", "REJECTED", "RECONCILIATION_REQUIRED"],
)
def test_category_f_valid_request_acknowledgement_binding(ack_status: str) -> None:
    """validate_request_acknowledgement_binding succeeds when all shared fields match."""
    req = _make_judge_request()
    ack = _make_acknowledgement(acknowledgement_status=ack_status)
    assert validate_request_acknowledgement_binding(req, ack) is None


@pytest.mark.parametrize(
    "mismatch_kwargs",
    [
        {"evaluation_id": "eval_other_02"},
        {"evaluation_protocol_version": "proto_v2"},
        {"campaign_id": "camp_other_02"},
        {"run_id": "run_other_02"},
        {"experiment_id": "exp_other_02"},
        {"attempt": 2},
        {"artifact_id": "art_other_02"},
        {"artifact_sha256": SYNTHETIC_SHA_1},
        {"provenance_sha256": SYNTHETIC_SHA_2},
        {"split_manifest_id": SYNTHETIC_SHA_F},
    ],
)
def test_category_f_request_acknowledgement_binding_rejects_every_field_mismatch(
    mismatch_kwargs: dict[str, object],
) -> None:
    """Single-field mismatch between JudgeRequest and acknowledgement raises JudgeGatewayValidationError."""
    req = _make_judge_request()
    ack = _make_acknowledgement(**mismatch_kwargs)  # type: ignore[arg-type]
    with pytest.raises(JudgeGatewayValidationError):
        validate_request_acknowledgement_binding(req, ack)


def test_category_f_request_acknowledgement_binding_rejects_corrupted_and_non_model_inputs() -> None:
    """Corrupted schema_version/scope/nested refs and wrong types fail closed without leakage."""
    req = _make_judge_request()
    bad_schema_ack = JudgeEvaluationAcknowledgement.model_construct(
        schema_version="2.0.0",
        evaluation_id=req.evaluation_id,
        candidate_reference=req.candidate_reference,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=req.evaluation_protocol_version,
        acknowledgement_status="ACCEPTED",
        audit_reference="audit_synth_01",
    )
    with pytest.raises(ValidationError):
        validate_request_acknowledgement_binding(req, bad_schema_ack)

    bad_scope_ack = JudgeEvaluationAcknowledgement.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id=req.evaluation_id,
        candidate_reference=req.candidate_reference,
        evaluation_scope="FINAL",
        evaluation_protocol_version=req.evaluation_protocol_version,
        acknowledgement_status="ACCEPTED",
        audit_reference="audit_synth_01",
    )
    with pytest.raises(ValidationError):
        validate_request_acknowledgement_binding(req, bad_scope_ack)

    bad_uri_ref = req.candidate_reference.model_copy(
        update={"artifact_uri": "camp_synth_01/exp_synth_01/attempt_999/pipeline.joblib"}
    )
    bad_uri_ack = _make_acknowledgement().model_copy(
        update={"candidate_reference": bad_uri_ref}
    )
    with pytest.raises(ValidationError):
        validate_request_acknowledgement_binding(req, bad_uri_ack)

    secret_marker = "secret-req-ack-leak"
    ack = _make_acknowledgement()
    with pytest.raises(JudgeGatewayValidationError) as exc1:
        validate_request_acknowledgement_binding({"bad": secret_marker}, ack)  # type: ignore[arg-type]
    assert secret_marker not in str(exc1.value)

    with pytest.raises(JudgeGatewayValidationError) as exc2:
        validate_request_acknowledgement_binding(req, {"bad": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc2.value)


@pytest.mark.parametrize(
    "retrieval_status",
    ["PENDING", "RELEASED", "WITHHELD", "REJECTED", "RECONCILIATION_REQUIRED"],
)
def test_category_f_valid_retrieval_request_result_binding(
    retrieval_status: str,
) -> None:
    """validate_retrieval_request_result_binding succeeds across all retrieval statuses."""
    ret_req = _make_retrieval_request()
    ret_res = _make_retrieval_result(retrieval_status=retrieval_status)
    assert validate_retrieval_request_result_binding(ret_req, ret_res) is None


@pytest.mark.parametrize(
    "mismatch_kwargs",
    [
        {"evaluation_id": "eval_other_02"},
        {"evaluation_protocol_version": "proto_v2"},
        {"campaign_id": "camp_other_02"},
        {"run_id": "run_other_02"},
        {"experiment_id": "exp_other_02"},
        {"attempt": 2},
        {"artifact_id": "art_other_02"},
        {"artifact_sha256": SYNTHETIC_SHA_1},
        {"provenance_sha256": SYNTHETIC_SHA_2},
        {"split_manifest_id": SYNTHETIC_SHA_F},
    ],
)
def test_category_f_retrieval_request_result_binding_rejects_every_field_mismatch(
    mismatch_kwargs: dict[str, object],
) -> None:
    """Single-field mismatch between retrieval request and result raises JudgeGatewayValidationError."""
    ret_req = _make_retrieval_request()
    ret_res = _make_retrieval_result(
        retrieval_status="PENDING",
        **mismatch_kwargs,  # type: ignore[arg-type]
    )
    with pytest.raises(JudgeGatewayValidationError):
        validate_retrieval_request_result_binding(ret_req, ret_res)


def test_category_f_retrieval_binding_rejects_corrupted_and_non_model_inputs() -> None:
    """Corrupted retrieval structures and invalid types fail closed without leaking payload values."""
    ret_req = _make_retrieval_request()
    ret_res = _make_retrieval_result(retrieval_status="RELEASED")

    bad_scope_res = JudgeFeedbackRetrievalResult.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id=ret_req.evaluation_id,
        candidate_reference=ret_req.candidate_reference,
        evaluation_scope="FINAL",
        evaluation_protocol_version=ret_req.evaluation_protocol_version,
        retrieval_status="PENDING",
        released_feedback=None,
        audit_reference="audit_synth_01",
    )
    with pytest.raises(ValidationError):
        validate_retrieval_request_result_binding(ret_req, bad_scope_res)

    bad_uri_ref = ret_req.candidate_reference.model_copy(
        update={"artifact_uri": "camp_synth_01/exp_synth_01/attempt_999/pipeline.joblib"}
    )
    bad_uri_req = ret_req.model_copy(update={"candidate_reference": bad_uri_ref})
    with pytest.raises(ValidationError):
        validate_retrieval_request_result_binding(bad_uri_req, ret_res)

    secret_marker = "secret-retrieval-leak"
    with pytest.raises(JudgeGatewayValidationError) as exc1:
        validate_retrieval_request_result_binding({"bad": secret_marker}, ret_res)  # type: ignore[arg-type]
    assert secret_marker not in str(exc1.value)

    with pytest.raises(JudgeGatewayValidationError) as exc2:
        validate_retrieval_request_result_binding(ret_req, {"bad": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc2.value)


# ---------------------------------------------------------------------------
# Category G — Initial campaign enforcement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2])
def test_category_g_initial_campaign_accepts_attempts_1_and_2(attempt: int) -> None:
    """Initial campaign gateway contracts and binding helpers accept attempts 1 and 2."""
    req = _make_judge_request(attempt=attempt, initial=True)
    ack = _make_acknowledgement(attempt=attempt, initial=True)
    ret_req = _make_retrieval_request(attempt=attempt, initial=True)
    released = _make_released_feedback(attempt=attempt, initial=True)
    ret_res = _make_retrieval_result(
        attempt=attempt, initial=True, released_feedback=released
    )
    private_fb = _make_private_feedback(attempt=attempt, initial=True)

    assert isinstance(
        validate_initial_campaign_evaluation_acknowledgement(ack),
        InitialCampaignJudgeEvaluationAcknowledgement,
    )
    assert isinstance(
        validate_initial_campaign_feedback_retrieval_request(ret_req),
        InitialCampaignJudgeFeedbackRetrievalRequest,
    )
    assert isinstance(
        validate_initial_campaign_released_validation_feedback(released),
        InitialCampaignReleasedValidationFeedback,
    )
    assert isinstance(
        validate_initial_campaign_feedback_retrieval_result(ret_res),
        InitialCampaignJudgeFeedbackRetrievalResult,
    )

    assert validate_initial_campaign_request_acknowledgement_binding(req, ack) is None
    assert validate_initial_campaign_retrieval_request_result_binding(ret_req, ret_res) is None
    assert validate_initial_campaign_private_released_feedback_binding(private_fb, released) is None


@pytest.mark.parametrize("attempt", [3, 10000])
def test_category_g_initial_campaign_rejects_attempts_3_and_10000_while_general_allows(
    attempt: int,
) -> None:
    """Attempts 3 and 10000 succeed on general gateway contracts and fail initial-campaign bounds."""
    gen_req = _make_judge_request(attempt=attempt, initial=False)
    gen_ack = _make_acknowledgement(attempt=attempt, initial=False)
    gen_ret_req = _make_retrieval_request(attempt=attempt, initial=False)
    gen_released = _make_released_feedback(attempt=attempt, initial=False)
    gen_ret_res = _make_retrieval_result(
        attempt=attempt, initial=False, released_feedback=gen_released
    )
    gen_private = _make_private_feedback(attempt=attempt, initial=False)

    assert validate_evaluation_acknowledgement(gen_ack) == gen_ack
    assert validate_feedback_retrieval_request(gen_ret_req) == gen_ret_req
    assert validate_released_validation_feedback(gen_released) == gen_released
    assert validate_feedback_retrieval_result(gen_ret_res) == gen_ret_res
    assert validate_request_acknowledgement_binding(gen_req, gen_ack) is None
    assert validate_retrieval_request_result_binding(gen_ret_req, gen_ret_res) is None
    assert validate_private_released_feedback_binding(gen_private, gen_released) is None

    with pytest.raises(ValidationError):
        InitialCampaignJudgeEvaluationAcknowledgement.model_validate(gen_ack)
    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedbackRetrievalRequest.model_validate(gen_ret_req)
    with pytest.raises(ValidationError):
        InitialCampaignReleasedValidationFeedback.model_validate(gen_released)
    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedbackRetrievalResult.model_validate(gen_ret_res)

    with pytest.raises(ValidationError):
        validate_initial_campaign_evaluation_acknowledgement(gen_ack)
    with pytest.raises(ValidationError):
        validate_initial_campaign_feedback_retrieval_request(gen_ret_req)
    with pytest.raises(ValidationError):
        validate_initial_campaign_released_validation_feedback(gen_released)
    with pytest.raises(ValidationError):
        validate_initial_campaign_feedback_retrieval_result(gen_ret_res)

    with pytest.raises(ValidationError):
        validate_initial_campaign_request_acknowledgement_binding(gen_req, gen_ack)
    with pytest.raises(ValidationError):
        validate_initial_campaign_retrieval_request_result_binding(gen_ret_req, gen_ret_res)
    with pytest.raises(ValidationError):
        validate_initial_campaign_private_released_feedback_binding(gen_private, gen_released)


def test_category_g_initial_subclass_widening_and_type_preservation() -> None:
    """Corrupted InitialCampaign* instances cannot widen through general models or validators."""
    valid_init_ack = _make_acknowledgement(attempt=1, initial=True)
    valid_init_req = _make_retrieval_request(attempt=1, initial=True)
    valid_init_rel = _make_released_feedback(attempt=1, initial=True)
    valid_init_res = _make_retrieval_result(
        attempt=1, initial=True, released_feedback=valid_init_rel
    )

    assert type(validate_evaluation_acknowledgement(valid_init_ack)) is InitialCampaignJudgeEvaluationAcknowledgement
    assert type(validate_feedback_retrieval_request(valid_init_req)) is InitialCampaignJudgeFeedbackRetrievalRequest
    assert type(validate_released_validation_feedback(valid_init_rel)) is InitialCampaignReleasedValidationFeedback
    assert type(validate_feedback_retrieval_result(valid_init_res)) is InitialCampaignJudgeFeedbackRetrievalResult

    bad_init_ident = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="camp_synth_01",
        run_id="run_synth_01",
        experiment_id="exp_synth_01",
        attempt=3,
    )
    bad_init_ref = InitialCampaignArtifactReference.model_construct(
        identity=bad_init_ident,
        artifact_id="art_synth_01",
        artifact_uri="camp_synth_01/exp_synth_01/attempt_003/pipeline.joblib",
        artifact_sha256=SYNTHETIC_SHA_A,
        provenance_sha256=SYNTHETIC_SHA_B,
        split_manifest_id=SYNTHETIC_SHA_C,
    )

    bad_ack = InitialCampaignJudgeEvaluationAcknowledgement.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id="eval_synth_01",
        candidate_reference=bad_init_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto_v1",
        acknowledgement_status="ACCEPTED",
        audit_reference="audit_synth_01",
    )
    bad_ret_req = InitialCampaignJudgeFeedbackRetrievalRequest.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id="eval_synth_01",
        candidate_reference=bad_init_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto_v1",
        authorization_id="auth_retrieve_01",
    )
    bad_released = InitialCampaignReleasedValidationFeedback.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id="eval_synth_01",
        candidate_reference=bad_init_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto_v1",
        judge_policy_version="policy_v1",
        execution_status="COMPLETED",
        verdict="PASS",
        eligible_for_champion_selection=True,
        audit_reference="audit_synth_01",
    )
    bad_ret_res = InitialCampaignJudgeFeedbackRetrievalResult.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id="eval_synth_01",
        candidate_reference=bad_init_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto_v1",
        retrieval_status="RELEASED",
        released_feedback=bad_released,
        audit_reference="audit_synth_01",
    )

    with pytest.raises(ValidationError):
        JudgeEvaluationAcknowledgement.model_validate(bad_ack)
    with pytest.raises(ValidationError):
        validate_evaluation_acknowledgement(bad_ack)

    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalRequest.model_validate(bad_ret_req)
    with pytest.raises(ValidationError):
        validate_feedback_retrieval_request(bad_ret_req)

    with pytest.raises(ValidationError):
        ReleasedValidationFeedback.model_validate(bad_released)
    with pytest.raises(ValidationError):
        validate_released_validation_feedback(bad_released)

    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult.model_validate(bad_ret_res)
    with pytest.raises(ValidationError):
        validate_feedback_retrieval_result(bad_ret_res)

    # Also protect nested released_feedback widening inside general retrieval result
    good_gen_ref = _make_reference(attempt=1, initial=False)
    bad_init_rel_attempt3 = InitialCampaignReleasedValidationFeedback.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id="eval_synth_01",
        candidate_reference=bad_init_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto_v1",
        judge_policy_version="policy_v1",
        execution_status="COMPLETED",
        verdict="PASS",
        eligible_for_champion_selection=True,
        audit_reference="audit_synth_01",
    )
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult.model_validate(
            {
                "schema_version": SCHEMA_VERSION,
                "evaluation_id": "eval_synth_01",
                "candidate_reference": good_gen_ref,
                "evaluation_scope": "VALIDATION",
                "evaluation_protocol_version": "proto_v1",
                "retrieval_status": "RELEASED",
                "released_feedback": bad_init_rel_attempt3,
                "audit_reference": "audit_synth_01",
            }
        )


def test_category_g_general_to_initial_conversion_and_json_erasure() -> None:
    """Valid general models with attempt 1 or 2 convert to initial subclasses and honor JSON type erasure."""
    gen_ack = _make_acknowledgement(attempt=2, initial=False)
    gen_ret_req = _make_retrieval_request(attempt=2, initial=False)
    gen_rel = _make_released_feedback(attempt=2, initial=False)
    gen_res = _make_retrieval_result(
        attempt=2, initial=False, released_feedback=gen_rel
    )

    init_ack = InitialCampaignJudgeEvaluationAcknowledgement.model_validate(gen_ack)
    init_req = InitialCampaignJudgeFeedbackRetrievalRequest.model_validate(gen_ret_req)
    init_rel = InitialCampaignReleasedValidationFeedback.model_validate(gen_rel)
    init_res = InitialCampaignJudgeFeedbackRetrievalResult.model_validate(gen_res)

    assert type(init_ack) is InitialCampaignJudgeEvaluationAcknowledgement
    assert type(init_req) is InitialCampaignJudgeFeedbackRetrievalRequest
    assert type(init_rel) is InitialCampaignReleasedValidationFeedback
    assert type(init_res) is InitialCampaignJudgeFeedbackRetrievalResult
    assert type(init_res.released_feedback) is InitialCampaignReleasedValidationFeedback

    # JSON type erasure: attempt=3 JSON passes general result, fails initial result
    gen_attempt3_json = _make_retrieval_result(attempt=3, initial=False).model_dump_json()
    restored_gen = JudgeFeedbackRetrievalResult.model_validate_json(gen_attempt3_json)
    assert type(restored_gen) is JudgeFeedbackRetrievalResult
    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedbackRetrievalResult.model_validate_json(gen_attempt3_json)

    # Wrong non-model inputs to initial validation and binding helpers raise JudgeGatewayValidationError
    for fn in (
        validate_initial_campaign_evaluation_acknowledgement,
        validate_initial_campaign_feedback_retrieval_request,
        validate_initial_campaign_released_validation_feedback,
        validate_initial_campaign_feedback_retrieval_result,
    ):
        with pytest.raises(JudgeGatewayValidationError):
            fn("not-a-model")  # type: ignore[arg-type]

    with pytest.raises(JudgeGatewayValidationError):
        validate_initial_campaign_request_acknowledgement_binding("bad", gen_ack)  # type: ignore[arg-type]
    with pytest.raises(JudgeGatewayValidationError):
        validate_initial_campaign_request_acknowledgement_binding(_make_judge_request(attempt=1), "bad")  # type: ignore[arg-type]
    with pytest.raises(JudgeGatewayValidationError):
        validate_initial_campaign_retrieval_request_result_binding("bad", gen_res)  # type: ignore[arg-type]
    with pytest.raises(JudgeGatewayValidationError):
        validate_initial_campaign_retrieval_request_result_binding(gen_ret_req, "bad")  # type: ignore[arg-type]
    with pytest.raises(JudgeGatewayValidationError):
        validate_initial_campaign_private_released_feedback_binding("bad", gen_rel)  # type: ignore[arg-type]
    with pytest.raises(JudgeGatewayValidationError):
        validate_initial_campaign_private_released_feedback_binding(_make_private_feedback(attempt=1), "bad")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Category H — Adversarial serialization
# ---------------------------------------------------------------------------


def test_category_h_rejects_unknown_fields_at_every_nested_level() -> None:
    """extra='forbid' rejects unexpected JSON keys at root, candidate_reference, identity, and released_feedback."""
    base_data = json.loads(_make_retrieval_result(retrieval_status="RELEASED").model_dump_json())

    # Root unknown key
    root_bad = json.loads(json.dumps(base_data))
    root_bad["unexpected_root"] = "x"
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult.model_validate_json(json.dumps(root_bad))

    # Nested candidate_reference unknown key
    ref_bad = json.loads(json.dumps(base_data))
    ref_bad["candidate_reference"]["unexpected_ref"] = "x"
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult.model_validate_json(json.dumps(ref_bad))

    # Nested identity unknown key
    ident_bad = json.loads(json.dumps(base_data))
    ident_bad["candidate_reference"]["identity"]["unexpected_ident"] = "x"
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult.model_validate_json(json.dumps(ident_bad))

    # Nested released_feedback unknown key
    rel_bad = json.loads(json.dumps(base_data))
    rel_bad["released_feedback"]["gate_results"] = []
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult.model_validate_json(json.dumps(rel_bad))


@pytest.mark.parametrize(
    "mutator",
    [
        lambda d: d.__setitem__("schema_version", 100),
        lambda d: d["candidate_reference"]["identity"].__setitem__("attempt", "1"),
        lambda d: d["candidate_reference"]["identity"].__setitem__("attempt", True),
        lambda d: d["released_feedback"].__setitem__("eligible_for_champion_selection", "true"),
        lambda d: d["released_feedback"].__setitem__("eligible_for_champion_selection", 1),
        lambda d: d.__setitem__("candidate_reference", []),
        lambda d: d["candidate_reference"]["identity"].__setitem__("campaign_id", "nul"),
        lambda d: d["candidate_reference"].__setitem__("artifact_sha256", "A" * 64),
        lambda d: d["candidate_reference"].__setitem__("artifact_sha256", "abc"),
        lambda d: d["candidate_reference"].__setitem__(
            "artifact_uri", "../camp_synth_01/exp_synth_01/attempt_001/pipeline.joblib"
        ),
    ],
)
def test_category_h_rejects_invalid_json_types_and_corrupted_serialized_refs(
    mutator: object,
) -> None:
    """Strict JSON deserialization rejects wrong primitive types and corrupted references."""
    data = json.loads(_make_retrieval_result(retrieval_status="RELEASED").model_dump_json())
    mutator(data)  # type: ignore[operator]
    with pytest.raises(ValidationError):
        JudgeFeedbackRetrievalResult.model_validate_json(json.dumps(data))


def test_category_h_serialized_acknowledgement_and_unreleased_results_contain_no_feedback() -> None:
    """Serialized acknowledgements and unreleased retrieval results expose zero empirical feedback."""
    forbidden_keys = {
        "verdict",
        "execution_status",
        "eligible_for_champion_selection",
        "metrics_envelope",
        "gate_results",
        "feedback_codes",
        "judge_policy_version",
        "metrics_report_sha256",
        "evaluation_dataset_identity",
        "mlflow_run_id",
        "duration_seconds",
    }

    ack_dict = json.loads(_make_acknowledgement(acknowledgement_status="ACCEPTED").model_dump_json())
    assert forbidden_keys.isdisjoint(ack_dict.keys())
    assert "released_feedback" not in ack_dict

    for status in ("PENDING", "WITHHELD", "REJECTED", "RECONCILIATION_REQUIRED"):
        res_dict = json.loads(_make_retrieval_result(retrieval_status=status).model_dump_json())
        assert forbidden_keys.isdisjoint(res_dict.keys())
        assert res_dict["released_feedback"] is None


# ---------------------------------------------------------------------------
# Category I — Private-to-released correspondence
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("execution_status", "verdict", "eligible"),
    [
        ("COMPLETED", "PASS", True),
        ("COMPLETED", "PASS", False),
        ("COMPLETED", "FAIL", False),
        ("COMPLETED", "INCONCLUSIVE", False),
        ("REJECTED", "FAIL", False),
        ("FAILED", "INCONCLUSIVE", False),
    ],
)
def test_category_i_valid_private_to_released_correspondence(
    execution_status: str,
    verdict: str,
    eligible: bool,
) -> None:
    """Private JudgeFeedback and ReleasedValidationFeedback bind cleanly when all shared fields match."""
    private_fb = _make_private_feedback(
        execution_status=execution_status,
        verdict=verdict,
        eligible_for_champion_selection=eligible,
    )
    released_fb = _make_released_feedback(
        execution_status=execution_status,
        verdict=verdict,
        eligible_for_champion_selection=eligible,
    )
    assert validate_private_released_feedback_binding(private_fb, released_fb) is None


@pytest.mark.parametrize(
    "mismatch_kwargs",
    [
        {"evaluation_id": "eval_mismatch_01"},
        {"evaluation_protocol_version": "proto_mismatch"},
        {"campaign_id": "camp_mismatch"},
        {"run_id": "run_mismatch"},
        {"experiment_id": "exp_mismatch"},
        {"attempt": 2},
        {"artifact_id": "art_mismatch"},
        {"artifact_sha256": SYNTHETIC_SHA_1},
        {"provenance_sha256": SYNTHETIC_SHA_2},
        {"split_manifest_id": SYNTHETIC_SHA_F},
        {"judge_policy_version": "policy_v99"},
        {"audit_reference": "audit_mismatch"},
    ],
)
def test_category_i_rejects_every_identity_protocol_policy_audit_mismatch(
    mismatch_kwargs: dict[str, object],
) -> None:
    """Mismatch on any shared identity, protocol, policy, or audit field raises JudgeGatewayValidationError."""
    private_fb = _make_private_feedback()
    released_fb = _make_released_feedback(**mismatch_kwargs)  # type: ignore[arg-type]
    with pytest.raises(JudgeGatewayValidationError):
        validate_private_released_feedback_binding(private_fb, released_fb)


@pytest.mark.parametrize(
    ("released_kwargs"),
    [
        {"execution_status": "REJECTED", "verdict": "FAIL", "eligible_for_champion_selection": False},
        {"execution_status": "COMPLETED", "verdict": "FAIL", "eligible_for_champion_selection": False},
        {"execution_status": "COMPLETED", "verdict": "PASS", "eligible_for_champion_selection": False},
    ],
)
def test_category_i_rejects_decision_and_eligibility_mismatches(
    released_kwargs: dict[str, object],
) -> None:
    """Mismatch on execution_status, verdict, or eligible_for_champion_selection fails correspondence."""
    private_fb = _make_private_feedback(
        execution_status="COMPLETED",
        verdict="PASS",
        eligible_for_champion_selection=True,
    )
    released_fb = _make_released_feedback(**released_kwargs)  # type: ignore[arg-type]
    with pytest.raises(JudgeGatewayValidationError):
        validate_private_released_feedback_binding(private_fb, released_fb)


def test_category_i_rejects_corrupted_inputs_and_does_not_mutate_or_authorize() -> None:
    """Corrupted private/released inputs fail closed; valid checks return None without side effects."""
    private_fb = _make_private_feedback()
    released_fb = _make_released_feedback()

    before_private_json = private_fb.model_dump_json()
    before_released_json = released_fb.model_dump_json()
    result = validate_private_released_feedback_binding(private_fb, released_fb)
    assert result is None
    assert private_fb.model_dump_json() == before_private_json
    assert released_fb.model_dump_json() == before_released_json

    bad_scope_released = ReleasedValidationFeedback.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id=private_fb.evaluation_id,
        candidate_reference=private_fb.candidate_reference,
        evaluation_scope="FINAL",
        evaluation_protocol_version=private_fb.evaluation_protocol_version,
        judge_policy_version=private_fb.judge_policy_version,
        execution_status=private_fb.execution_status,
        verdict=private_fb.verdict,
        eligible_for_champion_selection=private_fb.eligible_for_champion_selection,
        audit_reference=private_fb.audit_reference,
    )
    with pytest.raises(ValidationError):
        validate_private_released_feedback_binding(private_fb, bad_scope_released)

    bad_schema_private = JudgeFeedback.model_construct(
        schema_version="2.0.0",
        evaluation_id=private_fb.evaluation_id,
        candidate_reference=private_fb.candidate_reference,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=private_fb.evaluation_protocol_version,
        judge_policy_version=private_fb.judge_policy_version,
        execution_status=private_fb.execution_status,
        verdict=private_fb.verdict,
        eligible_for_champion_selection=private_fb.eligible_for_champion_selection,
        metrics_envelope=private_fb.metrics_envelope,
        gate_results=private_fb.gate_results,
        feedback_codes=private_fb.feedback_codes,
        audit_reference=private_fb.audit_reference,
    )
    with pytest.raises(ValidationError):
        validate_private_released_feedback_binding(bad_schema_private, released_fb)

    secret_marker = "secret-private-released-leak"
    with pytest.raises(JudgeGatewayValidationError) as exc1:
        validate_private_released_feedback_binding({"bad": secret_marker}, released_fb)  # type: ignore[arg-type]
    assert secret_marker not in str(exc1.value)

    with pytest.raises(JudgeGatewayValidationError) as exc2:
        validate_private_released_feedback_binding(private_fb, {"bad": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc2.value)


# ---------------------------------------------------------------------------
# Category J — Governance characterization
# ---------------------------------------------------------------------------


def test_category_j_gateway_contracts_do_not_authorize_dedup_or_consume_budget() -> None:
    """Same authorization_id or candidate identity validates repeatedly without ledger/budget/auth state."""
    req1 = _make_judge_request(evaluation_id="eval_dup_01", authorization_id="auth_same")
    req2 = _make_judge_request(evaluation_id="eval_dup_02", authorization_id="auth_same")
    ack1 = _make_acknowledgement(evaluation_id="eval_dup_01", acknowledgement_status="ACCEPTED")
    ack2 = _make_acknowledgement(evaluation_id="eval_dup_02", acknowledgement_status="ACCEPTED")

    assert validate_request_acknowledgement_binding(req1, ack1) is None
    assert validate_request_acknowledgement_binding(req2, ack2) is None


def test_category_j_gateway_contracts_do_not_close_optimization_or_authorize_release() -> None:
    """Retrieval requests and RELEASED projections perform structural checks only with no release/closure oracle."""
    ret_req = _make_retrieval_request(authorization_id="unverified_opaque_id")
    ret_res = _make_retrieval_result(retrieval_status="RELEASED")

    assert validate_feedback_retrieval_request(ret_req) == ret_req
    assert validate_retrieval_request_result_binding(ret_req, ret_res) is None
    assert not hasattr(ret_req, "optimization_closed")
    assert not hasattr(ret_res, "release_authorized")


def test_category_j_gateway_contracts_do_not_verify_gates_or_execution_completion() -> None:
    """ReleasedValidationFeedback does not inspect GateResult evidence or require evaluation runtime."""
    released_pass_ineligible = _make_released_feedback(
        execution_status="COMPLETED",
        verdict="PASS",
        eligible_for_champion_selection=False,
    )
    assert validate_released_validation_feedback(released_pass_ineligible) == released_pass_ineligible
    assert not hasattr(released_pass_ineligible, "gate_results")
    assert not hasattr(released_pass_ineligible, "metrics_envelope")


def test_category_j_gateway_contracts_never_permit_final_holdout_access() -> None:
    """All four gateway contract families strictly pin evaluation_scope to VALIDATION only."""
    for model_cls, builder in (
        (JudgeEvaluationAcknowledgement, _make_acknowledgement),
        (JudgeFeedbackRetrievalRequest, _make_retrieval_request),
        (ReleasedValidationFeedback, _make_released_feedback),
        (JudgeFeedbackRetrievalResult, _make_retrieval_result),
    ):
        payload = builder().model_dump()
        payload["evaluation_scope"] = "FINAL"
        with pytest.raises(ValidationError):
            model_cls.model_validate(payload)
