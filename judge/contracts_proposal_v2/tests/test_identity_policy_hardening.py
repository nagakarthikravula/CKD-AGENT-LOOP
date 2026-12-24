"""Synthetic adversarial tests for candidate identity policy boundary hardening (M3-DEV-004)."""

import json

import pytest
from pydantic import ValidationError

from contracts.artifact import (
    ArtifactIdentityBindingError,
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    canonical_artifact_uri,
    validate_artifact_identity_binding,
    validate_initial_campaign_artifact_binding,
)
from contracts.common import StrictContract
from contracts.identity import (
    CandidateExecutionIdentity,
    InitialCampaignExecutionIdentity,
)


DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
DIGEST_C = "c" * 64


class GeneralIdentityWrapper(StrictContract):
    identity: CandidateExecutionIdentity


def make_general_identity(
    campaign_id: str = "campaign-001",
    run_id: str = "run-001",
    experiment_id: str = "experiment-001",
    attempt: int = 1,
) -> CandidateExecutionIdentity:
    return CandidateExecutionIdentity(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
    )


def make_initial_identity(
    campaign_id: str = "campaign-001",
    run_id: str = "run-001",
    experiment_id: str = "experiment-001",
    attempt: int = 1,
) -> InitialCampaignExecutionIdentity:
    return InitialCampaignExecutionIdentity(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
    )


def make_artifact_dict(
    attempt: int = 1,
    campaign_id: str = "campaign-001",
    run_id: str = "run-001",
    experiment_id: str = "experiment-001",
) -> dict:
    return {
        "identity": {
            "campaign_id": campaign_id,
            "run_id": run_id,
            "experiment_id": experiment_id,
            "attempt": attempt,
        },
        "artifact_id": "artifact-001",
        "artifact_uri": f"{campaign_id}/{experiment_id}/attempt_{attempt:03d}/pipeline.joblib",
        "artifact_sha256": DIGEST_A,
        "provenance_sha256": DIGEST_B,
        "split_manifest_id": DIGEST_C,
    }


# ---------------------------------------------------------------------------
# 1. General identity preservation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2, 3, 10000])
def test_general_identity_attempts_remain_valid_and_keys_exclude_run_id(attempt):
    ident_a = make_general_identity(run_id="run-001", attempt=attempt)
    ident_b = make_general_identity(run_id="run-999", attempt=attempt)

    assert ident_a.attempt == attempt
    assert ident_a.logical_key() == ("campaign-001", "experiment-001")
    assert ident_a.execution_key() == ("campaign-001", "experiment-001", attempt)
    assert ident_a.execution_key() == ident_b.execution_key()


@pytest.mark.parametrize(
    ("attempt", "expected_uri"),
    [
        (3, "campaign-001/experiment-001/attempt_003/pipeline.joblib"),
        (10000, "campaign-001/experiment-001/attempt_10000/pipeline.joblib"),
    ],
)
def test_general_artifact_references_for_attempts_3_and_10000_remain_valid(attempt, expected_uri):
    ident = make_general_identity(attempt=attempt)
    ref = CandidateArtifactReference(
        identity=ident,
        artifact_id="artifact-001",
        artifact_uri=expected_uri,
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    assert ref.artifact_uri == expected_uri
    validate_artifact_identity_binding(ident, ref)


# ---------------------------------------------------------------------------
# 2. Initial campaign enforcement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2])
def test_initial_campaign_artifact_reference_accepts_attempts_1_and_2(attempt):
    ident = make_initial_identity(attempt=attempt)
    ref = InitialCampaignArtifactReference(
        identity=ident,
        artifact_id="artifact-001",
        artifact_uri=canonical_artifact_uri(ident),
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    assert ref.identity.attempt == attempt
    assert isinstance(ref.identity, InitialCampaignExecutionIdentity)


@pytest.mark.parametrize("bad_attempt", [3, 10000])
def test_initial_campaign_artifact_reference_rejects_attempts_outside_1_2(bad_attempt):
    gen_ident = make_general_identity(attempt=bad_attempt)
    with pytest.raises(ValidationError):
        InitialCampaignArtifactReference(
            identity=gen_ident,
            artifact_id="artifact-001",
            artifact_uri=canonical_artifact_uri(gen_ident),
            artifact_sha256=DIGEST_A,
            provenance_sha256=DIGEST_B,
            split_manifest_id=DIGEST_C,
        )

    raw_dict = make_artifact_dict(attempt=bad_attempt)
    with pytest.raises(ValidationError):
        InitialCampaignArtifactReference.model_validate(raw_dict)

    raw_json = json.dumps(raw_dict)
    with pytest.raises(ValidationError):
        InitialCampaignArtifactReference.model_validate_json(raw_json)


def test_general_identity_with_valid_attempt_1_accepted_at_initial_boundary():
    gen_ident = make_general_identity(attempt=1)
    revalidated_init = InitialCampaignExecutionIdentity.model_validate(gen_ident)
    assert isinstance(revalidated_init, InitialCampaignExecutionIdentity)

    ref = InitialCampaignArtifactReference(
        identity=gen_ident,
        artifact_id="artifact-001",
        artifact_uri=canonical_artifact_uri(gen_ident),
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    assert isinstance(ref.identity, InitialCampaignExecutionIdentity)
    assert ref.identity.attempt == 1


def test_corrupted_specialized_and_copied_inputs_rejected_at_initial_boundary():
    corrupted_init = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="campaign-001",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=3,
    )
    with pytest.raises(ValidationError):
        InitialCampaignArtifactReference(
            identity=corrupted_init,
            artifact_id="artifact-001",
            artifact_uri="campaign-001/experiment-001/attempt_003/pipeline.joblib",
            artifact_sha256=DIGEST_A,
            provenance_sha256=DIGEST_B,
            split_manifest_id=DIGEST_C,
        )

    copied_init = make_initial_identity(attempt=1).model_copy(update={"attempt": 3})
    with pytest.raises(ValidationError):
        InitialCampaignArtifactReference(
            identity=copied_init,
            artifact_id="artifact-001",
            artifact_uri="campaign-001/experiment-001/attempt_003/pipeline.joblib",
            artifact_sha256=DIGEST_A,
            provenance_sha256=DIGEST_B,
            split_manifest_id=DIGEST_C,
        )

    corrupted_nested_ref = InitialCampaignArtifactReference.model_construct(
        identity=corrupted_init,
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_003/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    with pytest.raises(ValidationError):
        InitialCampaignArtifactReference.model_validate(corrupted_nested_ref)


# ---------------------------------------------------------------------------
# 3. Subclass widening prevention and type-erasure characterization
# ---------------------------------------------------------------------------


def test_corrupted_specialized_identity_rejected_at_general_identity_and_artifact_boundaries():
    corrupted_init = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="campaign-001",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=3,
    )

    with pytest.raises(ValidationError):
        CandidateExecutionIdentity.model_validate(corrupted_init)

    with pytest.raises(ValidationError):
        GeneralIdentityWrapper(identity=corrupted_init)

    with pytest.raises(ValidationError):
        CandidateArtifactReference(
            identity=corrupted_init,
            artifact_id="artifact-001",
            artifact_uri="campaign-001/experiment-001/attempt_003/pipeline.joblib",
            artifact_sha256=DIGEST_A,
            provenance_sha256=DIGEST_B,
            split_manifest_id=DIGEST_C,
        )

    with pytest.raises(ValidationError):
        CandidateArtifactReference.model_validate(
            {
                "identity": corrupted_init,
                "artifact_id": "artifact-001",
                "artifact_uri": "campaign-001/experiment-001/attempt_003/pipeline.joblib",
                "artifact_sha256": DIGEST_A,
                "provenance_sha256": DIGEST_B,
                "split_manifest_id": DIGEST_C,
            }
        )

    corrupted_initial_ref = InitialCampaignArtifactReference.model_construct(
        identity=make_general_identity(attempt=3),
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_003/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    with pytest.raises(ValidationError):
        CandidateArtifactReference.model_validate(corrupted_initial_ref)


def test_valid_specialized_identity_works_in_general_boundaries_and_characterizes_type_erasure():
    """Characterization: valid InitialCampaignExecutionIdentity passes general boundaries,
    but general fields/JSON erase Python subclass type to CandidateExecutionIdentity.
    """
    valid_init = make_initial_identity(attempt=2)
    wrapper = GeneralIdentityWrapper(identity=valid_init)
    assert wrapper.identity.attempt == 2
    assert type(wrapper.identity) is CandidateExecutionIdentity

    general_ref = CandidateArtifactReference(
        identity=valid_init,
        artifact_id="artifact-001",
        artifact_uri=canonical_artifact_uri(valid_init),
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    assert type(general_ref.identity) is CandidateExecutionIdentity
    assert "InitialCampaign" not in general_ref.model_dump_json()


def test_serialized_general_payload_with_attempt_3_cannot_bypass_initial_policy():
    general_ref = CandidateArtifactReference(**make_artifact_dict(attempt=3))
    general_json = general_ref.model_dump_json()

    with pytest.raises(ValidationError):
        InitialCampaignArtifactReference.model_validate_json(general_json)


# ---------------------------------------------------------------------------
# 4. Initial campaign binding helper
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2])
def test_validate_initial_campaign_artifact_binding_accepts_attempts_1_and_2(attempt):
    init_ident = make_initial_identity(attempt=attempt)
    init_ref = InitialCampaignArtifactReference(
        identity=init_ident,
        artifact_id="artifact-001",
        artifact_uri=canonical_artifact_uri(init_ident),
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    validate_initial_campaign_artifact_binding(init_ident, init_ref)

    # Also accepts valid general instances whose attempt is within 1-2.
    gen_ident = make_general_identity(attempt=attempt)
    gen_ref = CandidateArtifactReference(**make_artifact_dict(attempt=attempt))
    validate_initial_campaign_artifact_binding(gen_ident, gen_ref)


@pytest.mark.parametrize("attempt", [3, 10000])
def test_validate_initial_campaign_artifact_binding_rejects_general_attempts_above_2(attempt):
    gen_ident = make_general_identity(attempt=attempt)
    gen_ref = CandidateArtifactReference(**make_artifact_dict(attempt=attempt))

    with pytest.raises(ValidationError):
        validate_initial_campaign_artifact_binding(gen_ident, gen_ref)


@pytest.mark.parametrize(
    "override",
    [
        {"campaign_id": "campaign-999"},
        {"run_id": "run-999"},
        {"experiment_id": "experiment-999"},
        {"attempt": 2},
    ],
)
def test_validate_initial_campaign_artifact_binding_rejects_mismatches_with_static_messages(override):
    init_ref = InitialCampaignArtifactReference(**make_artifact_dict(attempt=1))
    mismatched_expected = make_initial_identity(**override)

    with pytest.raises(ArtifactIdentityBindingError) as exc_info:
        validate_initial_campaign_artifact_binding(mismatched_expected, init_ref)

    message = str(exc_info.value)
    for raw in ("campaign-999", "run-999", "experiment-999", "campaign-001", "pipeline.joblib"):
        assert raw not in message


def test_validate_initial_campaign_artifact_binding_rejects_uri_mismatch_and_corrupted_inputs():
    expected = make_initial_identity(attempt=1)
    valid_ref = InitialCampaignArtifactReference(**make_artifact_dict(attempt=1))

    mismatched_uri_ref = valid_ref.model_copy(
        update={"artifact_uri": "campaign-001/experiment-001/attempt_002/pipeline.joblib"}
    )
    with pytest.raises(ValidationError):
        validate_initial_campaign_artifact_binding(expected, mismatched_uri_ref)

    corrupted_expected = CandidateExecutionIdentity.model_construct(
        campaign_id="con",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=1,
    )
    with pytest.raises(ValidationError):
        validate_initial_campaign_artifact_binding(corrupted_expected, valid_ref)

    corrupted_nested_ref = CandidateArtifactReference.model_construct(
        identity=CandidateExecutionIdentity.model_construct(
            campaign_id="BAD_ID",
            run_id="run-001",
            experiment_id="experiment-001",
            attempt=1,
        ),
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_001/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    with pytest.raises(ValidationError):
        validate_initial_campaign_artifact_binding(expected, corrupted_nested_ref)


def test_validate_initial_campaign_artifact_binding_rejects_non_model_inputs():
    expected = make_initial_identity(attempt=1)
    valid_ref = InitialCampaignArtifactReference(**make_artifact_dict(attempt=1))

    with pytest.raises(ArtifactIdentityBindingError) as exc_a:
        validate_initial_campaign_artifact_binding(make_artifact_dict(attempt=1)["identity"], valid_ref)  # type: ignore[arg-type]
    assert "campaign-001" not in str(exc_a.value)

    with pytest.raises(ArtifactIdentityBindingError) as exc_b:
        validate_initial_campaign_artifact_binding(expected, None)  # type: ignore[arg-type]
    assert "campaign-001" not in str(exc_b.value)


# ---------------------------------------------------------------------------
# 5. Canonical path generation boundary checks
# ---------------------------------------------------------------------------


def test_canonical_artifact_uri_valid_general_and_high_attempt_formatting():
    assert (
        canonical_artifact_uri(make_initial_identity(attempt=1))
        == "campaign-001/experiment-001/attempt_001/pipeline.joblib"
    )
    assert (
        canonical_artifact_uri(make_general_identity(attempt=1000))
        == "campaign-001/experiment-001/attempt_1000/pipeline.joblib"
    )
    assert (
        canonical_artifact_uri(make_general_identity(attempt=10000))
        == "campaign-001/experiment-001/attempt_10000/pipeline.joblib"
    )


def test_canonical_artifact_uri_rejects_corrupted_attempts_identifiers_and_types():
    corrupted_attempt_zero = CandidateExecutionIdentity.model_construct(
        campaign_id="campaign-001",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=0,
    )
    with pytest.raises(ValidationError):
        canonical_artifact_uri(corrupted_attempt_zero)

    corrupted_initial_attempt_3 = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="campaign-001",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=3,
    )
    with pytest.raises(ValidationError):
        canonical_artifact_uri(corrupted_initial_attempt_3)

    corrupted_identifier = CandidateExecutionIdentity.model_construct(
        campaign_id="con",
        run_id="run-001",
        experiment_id="../bad",
        attempt=1,
    )
    with pytest.raises(ValidationError):
        canonical_artifact_uri(corrupted_identifier)

    with pytest.raises(ArtifactIdentityBindingError):
        canonical_artifact_uri({"campaign_id": "campaign-001"})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 6. Serialization round trips under initial campaign policy
# ---------------------------------------------------------------------------


def test_initial_campaign_artifact_reference_json_round_trip():
    init_ref = InitialCampaignArtifactReference(**make_artifact_dict(attempt=2))
    serialized = init_ref.model_dump_json()
    rehydrated = InitialCampaignArtifactReference.model_validate_json(serialized)

    assert rehydrated == init_ref
    assert isinstance(rehydrated.identity, InitialCampaignExecutionIdentity)
    validate_initial_campaign_artifact_binding(init_ref.identity, rehydrated)
