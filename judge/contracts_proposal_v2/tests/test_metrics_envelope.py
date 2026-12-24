"""Synthetic regression tests for provisional JudgeMetricsEnvelope contracts (Step 2.5.4)."""

import json

import pytest
from pydantic import ValidationError

from contracts.artifact import (
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    canonical_artifact_uri,
)
from contracts.common import StrictContract
from contracts.identity import (
    CandidateExecutionIdentity,
    InitialCampaignExecutionIdentity,
)
from contracts.judge_request import (
    InitialCampaignJudgeRequest,
    JudgeRequest,
)
from contracts.metrics_envelope import (
    InitialCampaignJudgeMetricsEnvelope,
    JudgeMetricsEnvelope,
    MetricsEnvelopeValidationError,
    validate_initial_campaign_metrics_envelope,
    validate_initial_campaign_request_metrics_binding,
    validate_metrics_envelope,
    validate_request_metrics_binding,
)


DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
DIGEST_C = "c" * 64
DIGEST_D = "d" * 64
DIGEST_E = "e" * 64
DIGEST_ALT = "f" * 64


class EnvelopeBoundaryWrapper(StrictContract):
    envelope: JudgeMetricsEnvelope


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


def valid_request(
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


def valid_envelope_payload(
    attempt: int = 1,
    initial: bool = False,
    evaluation_id: str = "eval-001",
    evaluation_protocol_version: str = "proto-v1",
    evaluation_dataset_identity: str = DIGEST_D,
    judge_policy_version: str = "policy-v1",
    metrics_report_sha256: str = DIGEST_E,
    **ref_overrides,
) -> dict:
    return {
        "schema_version": "1.0.0",
        "evaluation_id": evaluation_id,
        "candidate_reference": make_candidate_ref(attempt=attempt, initial=initial, **ref_overrides),
        "evaluation_scope": "VALIDATION",
        "evaluation_protocol_version": evaluation_protocol_version,
        "evaluation_dataset_identity": evaluation_dataset_identity,
        "judge_policy_version": judge_policy_version,
        "metrics_report_sha256": metrics_report_sha256,
    }


# ---------------------------------------------------------------------------
# Valid general and initial envelopes
# ---------------------------------------------------------------------------


def test_valid_general_and_initial_metrics_envelopes():
    general = JudgeMetricsEnvelope(**valid_envelope_payload(attempt=3, initial=False))
    initial = InitialCampaignJudgeMetricsEnvelope(**valid_envelope_payload(attempt=1, initial=True))

    assert general.schema_version == "1.0.0"
    assert general.evaluation_scope == "VALIDATION"
    assert general.candidate_reference.identity.attempt == 3
    assert isinstance(initial.candidate_reference, InitialCampaignArtifactReference)
    assert initial.candidate_reference.identity.attempt == 1


@pytest.mark.parametrize("attempt", [1, 2, 3, 10000])
def test_general_attempt_boundaries_accepted(attempt):
    env = JudgeMetricsEnvelope(**valid_envelope_payload(attempt=attempt, initial=False))
    assert env.candidate_reference.identity.attempt == attempt


@pytest.mark.parametrize("attempt", [1, 2])
def test_initial_attempt_boundaries_accepted(attempt):
    env = InitialCampaignJudgeMetricsEnvelope(**valid_envelope_payload(attempt=attempt, initial=True))
    assert env.candidate_reference.identity.attempt == attempt


# ---------------------------------------------------------------------------
# Missing fields, invalid identifiers, invalid digests, prohibited scopes/fields
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_field",
    [
        "evaluation_id",
        "candidate_reference",
        "evaluation_scope",
        "evaluation_protocol_version",
        "evaluation_dataset_identity",
        "judge_policy_version",
        "metrics_report_sha256",
    ],
)
def test_missing_required_fields_rejected(missing_field):
    payload = valid_envelope_payload()
    del payload[missing_field]

    with pytest.raises(ValidationError):
        JudgeMetricsEnvelope(**payload)


@pytest.mark.parametrize("bad_version", ["2.0.0", "1.0.1", "", 1, None])
def test_unsupported_schema_versions_rejected(bad_version):
    payload = valid_envelope_payload()
    payload["schema_version"] = bad_version

    with pytest.raises(ValidationError):
        JudgeMetricsEnvelope(**payload)


@pytest.mark.parametrize("id_field", ["evaluation_id", "evaluation_protocol_version", "judge_policy_version"])
@pytest.mark.parametrize("bad_id", ["", None, 123, True, "con", "EVAL-001", "../bad", "a b"])
def test_invalid_envelope_identifiers_rejected(id_field, bad_id):
    payload = valid_envelope_payload()
    payload[id_field] = bad_id

    with pytest.raises(ValidationError):
        JudgeMetricsEnvelope(**payload)


@pytest.mark.parametrize("digest_field", ["evaluation_dataset_identity", "metrics_report_sha256"])
@pytest.mark.parametrize("bad_digest", ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "dataset-v1", None])
def test_invalid_dataset_and_report_digests_rejected(digest_field, bad_digest):
    payload = valid_envelope_payload()
    payload[digest_field] = bad_digest

    with pytest.raises(ValidationError):
        JudgeMetricsEnvelope(**payload)


@pytest.mark.parametrize(
    "bad_scope",
    ["FINAL", "TEST", "TRAIN", "DEVELOPMENT", "CV", "validation", "", None],
)
def test_prohibited_scopes_rejected(bad_scope):
    payload = valid_envelope_payload()
    payload["evaluation_scope"] = bad_scope

    with pytest.raises(ValidationError):
        JudgeMetricsEnvelope(**payload)


@pytest.mark.parametrize(
    "prohibited_field",
    [
        "unexpected_field",
        "raw_metrics",
        "metrics",
        "metrics_report",
        "confusion_matrix",
        "calibration_summary",
        "auroc",
        "brier_score",
        "predictions",
        "probabilities",
        "raw_patient_data",
        "patient_ids",
        "target_labels",
        "is_authorized",
        "allow_validation",
        "optimization_closed",
        "force_evaluation",
        "override_budget",
    ],
)
def test_unknown_raw_metrics_data_and_authority_fields_rejected(prohibited_field):
    payload = valid_envelope_payload()
    payload[prohibited_field] = {"synthetic": True}

    with pytest.raises(ValidationError):
        JudgeMetricsEnvelope(**payload)


# ---------------------------------------------------------------------------
# Initial campaign enforcement, conversion, and subclass-widening protection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_attempt", [3, 10000])
def test_initial_envelope_rejects_attempts_above_2(bad_attempt):
    gen_env = JudgeMetricsEnvelope(**valid_envelope_payload(attempt=bad_attempt, initial=False))

    with pytest.raises(ValidationError):
        InitialCampaignJudgeMetricsEnvelope(**valid_envelope_payload(attempt=bad_attempt, initial=False))
    with pytest.raises(ValidationError):
        InitialCampaignJudgeMetricsEnvelope.model_validate(gen_env)
    with pytest.raises(ValidationError):
        validate_initial_campaign_metrics_envelope(gen_env)


@pytest.mark.parametrize("attempt", [1, 2])
def test_general_to_initial_envelope_conversion(attempt):
    gen_env = JudgeMetricsEnvelope(**valid_envelope_payload(attempt=attempt, initial=False))
    converted = validate_initial_campaign_metrics_envelope(gen_env)

    assert isinstance(converted, InitialCampaignJudgeMetricsEnvelope)
    assert isinstance(converted.candidate_reference, InitialCampaignArtifactReference)
    assert converted.candidate_reference.identity.attempt == attempt


def test_corrupted_specialized_nested_and_copied_envelopes_rejected():
    corrupted_init_env = InitialCampaignJudgeMetricsEnvelope.model_construct(
        schema_version="1.0.0",
        evaluation_id="eval-001",
        candidate_reference=make_candidate_ref(attempt=3, initial=False),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        evaluation_dataset_identity=DIGEST_D,
        judge_policy_version="policy-v1",
        metrics_report_sha256=DIGEST_E,
    )
    with pytest.raises(ValidationError):
        JudgeMetricsEnvelope.model_validate(corrupted_init_env)
    with pytest.raises(ValidationError):
        EnvelopeBoundaryWrapper(envelope=corrupted_init_env)
    with pytest.raises(ValidationError):
        validate_metrics_envelope(corrupted_init_env)

    corrupted_nested = JudgeMetricsEnvelope.model_construct(
        schema_version="1.0.0",
        evaluation_id="eval-001",
        candidate_reference=CandidateArtifactReference.model_construct(
            identity=CandidateExecutionIdentity.model_construct(
                campaign_id="con",
                run_id="run-001",
                experiment_id="experiment-001",
                attempt=0,
            ),
            artifact_id="artifact-001",
            artifact_uri="campaign-001/experiment-001/attempt_001/pipeline.joblib",
            artifact_sha256=DIGEST_A,
            provenance_sha256=DIGEST_B,
            split_manifest_id=DIGEST_C,
        ),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        evaluation_dataset_identity=DIGEST_D,
        judge_policy_version="policy-v1",
        metrics_report_sha256=DIGEST_E,
    )
    with pytest.raises(ValidationError):
        validate_metrics_envelope(corrupted_nested)

    valid_env = JudgeMetricsEnvelope(**valid_envelope_payload(attempt=1))
    copied_bad = valid_env.model_copy(update={"evaluation_dataset_identity": "not-hex"})
    with pytest.raises(ValidationError):
        validate_metrics_envelope(copied_bad)

    with pytest.raises(MetricsEnvelopeValidationError):
        validate_metrics_envelope({"invalid": True})  # type: ignore[arg-type]
    with pytest.raises(MetricsEnvelopeValidationError):
        validate_initial_campaign_metrics_envelope(None)  # type: ignore[arg-type]


def test_envelope_is_frozen():
    env = JudgeMetricsEnvelope(**valid_envelope_payload())

    with pytest.raises(ValidationError):
        env.metrics_report_sha256 = DIGEST_ALT

    with pytest.raises(ValidationError):
        env.candidate_reference.artifact_id = "artifact-002"


# ---------------------------------------------------------------------------
# JSON round trips and post-deserialization policy enforcement
# ---------------------------------------------------------------------------


def test_envelope_json_round_trips_and_initial_policy_rejection():
    gen_env = JudgeMetricsEnvelope(**valid_envelope_payload(attempt=3, initial=False))
    gen_json = gen_env.model_dump_json()
    assert JudgeMetricsEnvelope.model_validate_json(gen_json) == gen_env

    with pytest.raises(ValidationError):
        InitialCampaignJudgeMetricsEnvelope.model_validate_json(gen_json)

    init_env = InitialCampaignJudgeMetricsEnvelope(**valid_envelope_payload(attempt=2, initial=True))
    init_json = init_env.model_dump_json()
    init_rt = InitialCampaignJudgeMetricsEnvelope.model_validate_json(init_json)
    assert init_rt == init_env
    assert isinstance(init_rt, InitialCampaignJudgeMetricsEnvelope)


# ---------------------------------------------------------------------------
# Request-to-metrics binding (all 13 fields + non-compared envelope fields)
# ---------------------------------------------------------------------------


def test_request_metrics_binding_accepts_exact_match_and_ignores_runtime_policy_digests():
    req = valid_request(attempt=3, initial=False)
    env = JudgeMetricsEnvelope(
        **valid_envelope_payload(
            attempt=3,
            initial=False,
            evaluation_dataset_identity=DIGEST_ALT,
            judge_policy_version="policy-v99",
        )
    )
    validate_request_metrics_binding(req, env)

    init_req = valid_request(attempt=2, initial=True)
    init_env = InitialCampaignJudgeMetricsEnvelope(**valid_envelope_payload(attempt=2, initial=True))
    validate_initial_campaign_request_metrics_binding(init_req, init_env)


@pytest.mark.parametrize(
    "env_override",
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
def test_request_metrics_binding_rejects_each_mismatched_field(env_override):
    req = valid_request(attempt=1, initial=False)
    env_kwargs = {"attempt": 1, "initial": False, **env_override}
    env = JudgeMetricsEnvelope(**valid_envelope_payload(**env_kwargs))

    with pytest.raises(MetricsEnvelopeValidationError) as exc_info:
        validate_request_metrics_binding(req, env)
    assert "eval-999" not in str(exc_info.value)
    assert DIGEST_ALT not in str(exc_info.value)


def test_request_metrics_binding_rejects_schema_version_scope_and_uri_mismatches():
    req = valid_request(attempt=1)
    env = JudgeMetricsEnvelope(**valid_envelope_payload(attempt=1))

    # Mismatched artifact_uri when identity matches (corrupted envelope)
    bad_uri_ref = CandidateArtifactReference.model_construct(
        identity=env.candidate_reference.identity,
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_002/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    bad_uri_env = env.model_copy(update={"candidate_reference": bad_uri_ref})
    with pytest.raises(ValidationError):
        validate_request_metrics_binding(req, bad_uri_env)

    # Mismatched schema_version / evaluation_scope caught by boundary validation
    bad_ver_env = env.model_copy(update={"schema_version": "2.0.0"})
    with pytest.raises(ValidationError):
        validate_request_metrics_binding(req, bad_ver_env)

    bad_scope_env = env.model_copy(update={"evaluation_scope": "FINAL"})
    with pytest.raises(ValidationError):
        validate_request_metrics_binding(req, bad_scope_env)


@pytest.mark.parametrize("bad_attempt", [3, 10000])
def test_initial_request_metrics_binding_rejects_general_attempts_above_2(bad_attempt):
    req = valid_request(attempt=bad_attempt, initial=False)
    env = JudgeMetricsEnvelope(**valid_envelope_payload(attempt=bad_attempt, initial=False))

    with pytest.raises(ValidationError):
        validate_initial_campaign_request_metrics_binding(req, env)


def test_request_metrics_binding_rejects_non_model_inputs():
    req = valid_request(attempt=1)
    env = JudgeMetricsEnvelope(**valid_envelope_payload(attempt=1))

    with pytest.raises(MetricsEnvelopeValidationError):
        validate_request_metrics_binding({}, env)  # type: ignore[arg-type]
    with pytest.raises(MetricsEnvelopeValidationError):
        validate_request_metrics_binding(req, None)  # type: ignore[arg-type]
    with pytest.raises(MetricsEnvelopeValidationError):
        validate_initial_campaign_request_metrics_binding({}, env)  # type: ignore[arg-type]
    with pytest.raises(MetricsEnvelopeValidationError):
        validate_initial_campaign_request_metrics_binding(req, {})  # type: ignore[arg-type]
