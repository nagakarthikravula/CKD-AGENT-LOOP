"""Synthetic regression tests for provisional JudgeRequest contracts (Step 2.5.3).

Tests marked as characterization tests document structural scope boundaries
(e.g., absence of persistent deduplication or authorization verification)
rather than claiming runtime governance enforcement.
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
from contracts.identity import (
    CandidateExecutionIdentity,
    InitialCampaignExecutionIdentity,
)
from contracts.judge_request import (
    InitialCampaignJudgeRequest,
    JudgeRequest,
    JudgeRequestValidationError,
    validate_initial_campaign_judge_request,
    validate_judge_request,
)


DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
DIGEST_C = "c" * 64


class RequestBoundaryWrapper(StrictContract):
    request: JudgeRequest


def make_candidate_ref(
    attempt: int = 1,
    initial: bool = False,
    campaign_id: str = "campaign-001",
    run_id: str = "run-001",
    experiment_id: str = "experiment-001",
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
        artifact_id="artifact-001",
        artifact_uri=canonical_artifact_uri(identity),
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )


def valid_request_payload(attempt: int = 1, initial: bool = False) -> dict:
    return {
        "schema_version": "1.0.0",
        "evaluation_id": "eval-001",
        "candidate_reference": make_candidate_ref(attempt=attempt, initial=initial),
        "evaluation_scope": "VALIDATION",
        "evaluation_protocol_version": "proto-v1",
        "authorization_id": "auth-001",
    }


# ---------------------------------------------------------------------------
# A. Valid request behavior
# ---------------------------------------------------------------------------


def test_valid_general_and_initial_judge_requests():
    general = JudgeRequest(**valid_request_payload(attempt=1, initial=False))
    initial = InitialCampaignJudgeRequest(**valid_request_payload(attempt=1, initial=True))

    assert general.schema_version == "1.0.0"
    assert general.evaluation_scope == "VALIDATION"
    assert general.candidate_identity() == general.candidate_reference.identity
    assert general.candidate_identity().execution_key() == ("campaign-001", "experiment-001", 1)

    assert initial.schema_version == "1.0.0"
    assert initial.evaluation_scope == "VALIDATION"
    assert isinstance(initial.candidate_reference, InitialCampaignArtifactReference)
    assert isinstance(initial.candidate_identity(), InitialCampaignExecutionIdentity)


@pytest.mark.parametrize("attempt", [1, 2, 3, 10000])
def test_general_judge_request_accepts_general_attempts(attempt):
    req = JudgeRequest(**valid_request_payload(attempt=attempt, initial=False))
    assert req.candidate_identity().attempt == attempt


@pytest.mark.parametrize("attempt", [1, 2])
def test_initial_campaign_judge_request_accepts_attempts_1_and_2(attempt):
    req = InitialCampaignJudgeRequest(**valid_request_payload(attempt=attempt, initial=True))
    assert req.candidate_identity().attempt == attempt


# ---------------------------------------------------------------------------
# B. Required field validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_field",
    [
        "evaluation_id",
        "candidate_reference",
        "evaluation_scope",
        "evaluation_protocol_version",
        "authorization_id",
    ],
)
def test_missing_required_fields_rejected(missing_field):
    payload = valid_request_payload()
    del payload[missing_field]

    with pytest.raises(ValidationError):
        JudgeRequest(**payload)


@pytest.mark.parametrize("bad_version", ["2.0.0", "1.0.1", "", 1, None])
def test_unsupported_schema_versions_rejected(bad_version):
    payload = valid_request_payload()
    payload["schema_version"] = bad_version

    with pytest.raises(ValidationError):
        JudgeRequest(**payload)


@pytest.mark.parametrize(
    "id_field",
    ["evaluation_id", "evaluation_protocol_version", "authorization_id"],
)
@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        None,
        123,
        True,
        ["eval-001"],
        "con",
        "prn",
        "aux",
        "nul",
        "com1",
        "lpt9",
        " eval-001",
        "eval-001 ",
        "eval 001",
        "eval\n",
        "../eval",
        "eval/001",
        "EVAL-001",
    ],
)
def test_invalid_request_identifiers_and_nulls_rejected(id_field, bad_id):
    payload = valid_request_payload()
    payload[id_field] = bad_id

    with pytest.raises(ValidationError):
        JudgeRequest(**payload)


def test_null_candidate_reference_rejected():
    payload = valid_request_payload()
    payload["candidate_reference"] = None

    with pytest.raises(ValidationError):
        JudgeRequest(**payload)


# ---------------------------------------------------------------------------
# C. Scope isolation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_scope",
    [
        "FINAL",
        "TEST",
        "TRAIN",
        "DEVELOPMENT",
        "CV",
        "validation",
        "UNKNOWN",
        "",
        None,
    ],
)
def test_prohibited_evaluation_scopes_rejected_on_general_and_initial(bad_scope):
    gen_payload = valid_request_payload(initial=False)
    gen_payload["evaluation_scope"] = bad_scope
    with pytest.raises(ValidationError):
        JudgeRequest(**gen_payload)

    init_payload = valid_request_payload(initial=True)
    init_payload["evaluation_scope"] = bad_scope
    with pytest.raises(ValidationError):
        InitialCampaignJudgeRequest(**init_payload)


# ---------------------------------------------------------------------------
# D. Authority isolation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "prohibited_field",
    [
        "is_authorized",
        "allow_validation",
        "optimization_closed",
        "force_evaluation",
        "skip_validation",
        "override_budget",
        "allow_final_test",
        "dataset_path",
        "holdout_path",
        "raw_patient_data",
        "patient_ids",
        "target_labels",
        "predictions",
        "probabilities",
        "model_object",
        "executable_code",
        "gate_thresholds",
        "verdict",
        "metric_overrides",
        "budget_override",
        "decision_threshold_override",
        "calibration_override",
        "trusted_runtime_context",
        "mlflow_credentials",
        "artifact_storage_root",
        "campaign_id",
        "run_id",
        "experiment_id",
        "attempt",
        "trial_id",
    ],
)
def test_prohibited_authority_data_and_duplicate_identity_fields_rejected(prohibited_field):
    payload = valid_request_payload()
    payload[prohibited_field] = True

    with pytest.raises(ValidationError):
        JudgeRequest(**payload)


@pytest.mark.parametrize("bad_auth", [True, False, 1, {}, ["auth-001"], None])
def test_authorization_id_rejects_non_string_and_boolean_values(bad_auth):
    payload = valid_request_payload()
    payload["authorization_id"] = bad_auth

    with pytest.raises(ValidationError):
        JudgeRequest(**payload)


# ---------------------------------------------------------------------------
# E. Nested reference validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "digest_field",
    ["artifact_sha256", "provenance_sha256", "split_manifest_id"],
)
def test_nested_invalid_sha256_digests_rejected(digest_field):
    ref_dict = make_candidate_ref().model_dump()
    ref_dict[digest_field] = "bad-digest"
    payload = valid_request_payload()
    payload["candidate_reference"] = ref_dict

    with pytest.raises(ValidationError):
        JudgeRequest(**payload)


def test_nested_incorrect_canonical_path_and_unknown_nested_fields_rejected():
    ref_dict = make_candidate_ref().model_dump()
    ref_dict["artifact_uri"] = "campaign-001/experiment-001/attempt_002/pipeline.joblib"
    payload = valid_request_payload()
    payload["candidate_reference"] = ref_dict

    with pytest.raises(ValidationError):
        JudgeRequest(**payload)

    extra_ref_dict = make_candidate_ref().model_dump()
    extra_ref_dict["cv_metrics"] = {"brier": 0.1}
    payload_extra = valid_request_payload()
    payload_extra["candidate_reference"] = extra_ref_dict

    with pytest.raises(ValidationError):
        JudgeRequest(**payload_extra)


def test_nested_corrupted_construct_and_model_copy_rejected():
    corrupted_ident = CandidateExecutionIdentity.model_construct(
        campaign_id="con",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=0,
    )
    corrupted_ref = CandidateArtifactReference.model_construct(
        identity=corrupted_ident,
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_001/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    payload = valid_request_payload()
    payload["candidate_reference"] = corrupted_ref
    with pytest.raises(ValidationError):
        JudgeRequest(**payload)

    copied_ref = make_candidate_ref().model_copy(
        update={"artifact_uri": "../escape/pipeline.joblib"}
    )
    payload_copied = valid_request_payload()
    payload_copied["candidate_reference"] = copied_ref
    with pytest.raises(ValidationError):
        JudgeRequest(**payload_copied)


# ---------------------------------------------------------------------------
# F. Initial campaign enforcement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_attempt", [3, 10000])
def test_general_attempts_above_2_rejected_under_initial_policy(bad_attempt):
    gen_req = JudgeRequest(**valid_request_payload(attempt=bad_attempt, initial=False))

    with pytest.raises(ValidationError):
        InitialCampaignJudgeRequest.model_validate(gen_req)

    with pytest.raises(ValidationError):
        validate_initial_campaign_judge_request(gen_req)

    with pytest.raises(ValidationError):
        InitialCampaignJudgeRequest(**valid_request_payload(attempt=bad_attempt, initial=False))


@pytest.mark.parametrize("attempt", [1, 2])
def test_general_attempts_1_and_2_convert_to_initial_campaign_judge_request(attempt):
    gen_req = JudgeRequest(**valid_request_payload(attempt=attempt, initial=False))
    converted = validate_initial_campaign_judge_request(gen_req)

    assert isinstance(converted, InitialCampaignJudgeRequest)
    assert isinstance(converted.candidate_reference, InitialCampaignArtifactReference)
    assert isinstance(converted.candidate_identity(), InitialCampaignExecutionIdentity)
    assert converted.candidate_identity().attempt == attempt


def test_corrupted_specialized_request_reference_and_identity_rejected_at_boundaries():
    bad_gen_ref = make_candidate_ref(attempt=3, initial=False)
    corrupted_init_req = InitialCampaignJudgeRequest.model_construct(
        schema_version="1.0.0",
        evaluation_id="eval-001",
        candidate_reference=bad_gen_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        authorization_id="auth-001",
    )
    with pytest.raises(ValidationError):
        JudgeRequest.model_validate(corrupted_init_req)
    with pytest.raises(ValidationError):
        RequestBoundaryWrapper(request=corrupted_init_req)
    with pytest.raises(ValidationError):
        validate_judge_request(corrupted_init_req)

    corrupted_init_ident = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="campaign-001",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=3,
    )
    corrupted_init_ref = InitialCampaignArtifactReference.model_construct(
        identity=corrupted_init_ident,
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_003/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    payload = valid_request_payload()
    payload["candidate_reference"] = corrupted_init_ref
    with pytest.raises(ValidationError):
        JudgeRequest(**payload)


def test_initial_policy_preserved_during_validate_judge_request():
    init_req = InitialCampaignJudgeRequest(**valid_request_payload(attempt=2, initial=True))
    validated = validate_judge_request(init_req)

    assert isinstance(validated, InitialCampaignJudgeRequest)
    assert isinstance(validated.candidate_reference, InitialCampaignArtifactReference)


# ---------------------------------------------------------------------------
# G. Immutability
# ---------------------------------------------------------------------------


def test_judge_request_and_nested_objects_are_frozen():
    req = JudgeRequest(**valid_request_payload())

    with pytest.raises(ValidationError):
        req.evaluation_id = "eval-002"

    with pytest.raises(ValidationError):
        req.authorization_id = "auth-002"

    with pytest.raises(ValidationError):
        req.candidate_reference.artifact_id = "artifact-002"

    with pytest.raises(ValidationError):
        req.candidate_reference.identity.attempt = 2


# ---------------------------------------------------------------------------
# H. Boundary helpers
# ---------------------------------------------------------------------------


def test_boundary_helpers_return_validated_models_and_reject_corrupted_or_non_model_inputs():
    gen_req = JudgeRequest(**valid_request_payload(attempt=3, initial=False))
    validated_gen = validate_judge_request(gen_req)
    assert validated_gen == gen_req

    init_req = InitialCampaignJudgeRequest(**valid_request_payload(attempt=1, initial=True))
    validated_init = validate_initial_campaign_judge_request(init_req)
    assert validated_init == init_req

    corrupted_req = JudgeRequest.model_construct(
        schema_version="1.0.0",
        evaluation_id="con",
        candidate_reference=make_candidate_ref(attempt=1),
        evaluation_scope="FINAL",
        evaluation_protocol_version="proto-v1",
        authorization_id="auth-001",
    )
    with pytest.raises(ValidationError):
        validate_judge_request(corrupted_req)
    with pytest.raises(ValidationError):
        validate_initial_campaign_judge_request(corrupted_req)

    copied_bad_scope = gen_req.model_copy(update={"evaluation_scope": "FINAL"})
    with pytest.raises(ValidationError):
        validate_judge_request(copied_bad_scope)

    with pytest.raises(JudgeRequestValidationError) as exc_gen:
        validate_judge_request({"secret_path": "/restricted/holdout.parquet"})  # type: ignore[arg-type]
    assert "/restricted/holdout.parquet" not in str(exc_gen.value)

    with pytest.raises(JudgeRequestValidationError) as exc_init:
        validate_initial_campaign_judge_request(None)  # type: ignore[arg-type]
    assert "None" not in str(exc_init.value)


# ---------------------------------------------------------------------------
# I. Serialization
# ---------------------------------------------------------------------------


def test_judge_request_json_round_trip_and_policy_enforcement():
    gen_req = JudgeRequest(**valid_request_payload(attempt=3, initial=False))
    gen_json = gen_req.model_dump_json()
    assert JudgeRequest.model_validate_json(gen_json) == gen_req

    with pytest.raises(ValidationError):
        InitialCampaignJudgeRequest.model_validate_json(gen_json)

    init_req = InitialCampaignJudgeRequest(**valid_request_payload(attempt=2, initial=True))
    init_json = init_req.model_dump_json()
    init_rt = InitialCampaignJudgeRequest.model_validate_json(init_json)
    assert init_rt == init_req
    assert isinstance(init_rt, InitialCampaignJudgeRequest)

    final_dict = json.loads(gen_json)
    final_dict["evaluation_scope"] = "FINAL"
    with pytest.raises(ValidationError):
        JudgeRequest.model_validate_json(json.dumps(final_dict))


# ---------------------------------------------------------------------------
# J. Identity and authorization characterization
# ---------------------------------------------------------------------------


def test_characterization_distinct_evaluation_ids_can_reference_same_candidate():
    """Characterization: structural schema does not deduplicate evaluation_id against candidate identity."""
    payload_a = valid_request_payload(attempt=1)
    payload_a["evaluation_id"] = "eval-001"
    payload_b = valid_request_payload(attempt=1)
    payload_b["evaluation_id"] = "eval-002"

    req_a = JudgeRequest(**payload_a)
    req_b = JudgeRequest(**payload_b)

    assert req_a.evaluation_id != req_b.evaluation_id
    assert req_a.candidate_identity() == req_b.candidate_identity()
    assert req_a.candidate_identity().execution_key() == req_b.candidate_identity().execution_key()


def test_characterization_syntactic_authorization_id_does_not_verify_authorization():
    """Characterization: opaque authorization_id passes structural checks without ledger verification."""
    payload = valid_request_payload(attempt=1)
    payload["authorization_id"] = "unverified-synthetic-auth-id"

    req = validate_judge_request(JudgeRequest(**payload))
    assert req.authorization_id == "unverified-synthetic-auth-id"
