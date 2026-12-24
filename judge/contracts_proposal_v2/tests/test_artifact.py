"""Synthetic regression tests for provisional artifact reference and binding contracts."""

import pytest
from pydantic import ValidationError

from contracts.artifact import (
    ArtifactIdentityBindingError,
    CandidateArtifactReference,
    canonical_artifact_uri,
    validate_artifact_identity_binding,
)
from contracts.identity import (
    CandidateExecutionIdentity,
    InitialCampaignExecutionIdentity,
)


DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
DIGEST_C = "c" * 64


def make_identity(
    campaign_id: str = "campaign-001",
    run_id: str = "run-001",
    experiment_id: str = "experiment-001",
    attempt: int = 1,
    initial: bool = False,
) -> CandidateExecutionIdentity:
    cls = InitialCampaignExecutionIdentity if initial else CandidateExecutionIdentity
    return cls(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
    )


def valid_artifact_payload(attempt: int = 1):
    identity = make_identity(attempt=attempt)
    return {
        "identity": identity,
        "artifact_id": "artifact-001",
        "artifact_uri": canonical_artifact_uri(identity),
        "artifact_sha256": DIGEST_A,
        "provenance_sha256": DIGEST_B,
        "split_manifest_id": DIGEST_C,
    }


# ---------------------------------------------------------------------------
# C. Artifact reference tests
# ---------------------------------------------------------------------------


def test_valid_complete_artifact_reference_and_identical_digests_permitted():
    ref = CandidateArtifactReference(**valid_artifact_payload())
    assert ref.artifact_uri == "campaign-001/experiment-001/attempt_001/pipeline.joblib"
    assert ref.artifact_id == "artifact-001"

    # Equal digests are not artificially forbidden by syntax validation.
    same_digests = valid_artifact_payload()
    same_digests["provenance_sha256"] = DIGEST_A
    same_digests["split_manifest_id"] = DIGEST_A
    ref_same = CandidateArtifactReference(**same_digests)
    assert ref_same.artifact_sha256 == ref_same.split_manifest_id


@pytest.mark.parametrize(
    ("attempt", "expected_segment"),
    [
        (1, "attempt_001"),
        (2, "attempt_002"),
        (999, "attempt_999"),
        (1000, "attempt_1000"),
        (10000, "attempt_10000"),
    ],
)
def test_canonical_artifact_paths_for_attempt_widths(attempt, expected_segment):
    ref = CandidateArtifactReference(**valid_artifact_payload(attempt=attempt))
    assert ref.artifact_uri == f"campaign-001/experiment-001/{expected_segment}/pipeline.joblib"


@pytest.mark.parametrize(
    "bad_artifact_id",
    ["", "con", "ARTIFACT-001", "../artifact", "artifact/001", "artifact 001"],
)
def test_invalid_artifact_id_rejected(bad_artifact_id):
    payload = valid_artifact_payload()
    payload["artifact_id"] = bad_artifact_id

    with pytest.raises(ValidationError):
        CandidateArtifactReference(**payload)


@pytest.mark.parametrize(
    "missing_field",
    ["identity", "artifact_id", "artifact_uri", "artifact_sha256", "provenance_sha256", "split_manifest_id"],
)
def test_missing_required_fields_rejected(missing_field):
    payload = valid_artifact_payload()
    del payload[missing_field]

    with pytest.raises(ValidationError):
        CandidateArtifactReference(**payload)


@pytest.mark.parametrize(
    "unexpected_field",
    ["cv_metrics", "fold_metrics", "cv_summary", "trial_id", "unexpected"],
)
def test_unexpected_fields_rejected(unexpected_field):
    payload = valid_artifact_payload()
    payload[unexpected_field] = {"synthetic": True}

    with pytest.raises(ValidationError):
        CandidateArtifactReference(**payload)


@pytest.mark.parametrize(
    "digest_field",
    ["artifact_sha256", "provenance_sha256", "split_manifest_id"],
)
@pytest.mark.parametrize(
    "bad_digest",
    [
        "a" * 63,
        "a" * 65,
        "A" * 64,
        "g" * 64,
        "split-manifest-v2",
        "development-folds-001",
        "sha256:abc123",
    ],
)
def test_invalid_sha256_digests_and_descriptive_manifest_ids_rejected(digest_field, bad_digest):
    payload = valid_artifact_payload()
    payload[digest_field] = bad_digest

    with pytest.raises(ValidationError):
        CandidateArtifactReference(**payload)


@pytest.mark.parametrize(
    "bad_uri",
    [
        # Absolute Windows paths
        r"C:\campaign-001\experiment-001\attempt_001\pipeline.joblib",
        "C:/campaign-001/experiment-001/attempt_001/pipeline.joblib",
        # Absolute POSIX path
        "/campaign-001/experiment-001/attempt_001/pipeline.joblib",
        # Drive-relative path
        "C:campaign-001/experiment-001/attempt_001/pipeline.joblib",
        # UNC paths
        r"\\server\share\campaign-001\experiment-001\attempt_001\pipeline.joblib",
        "//server/share/campaign-001/experiment-001/attempt_001/pipeline.joblib",
        # Backslash separators
        r"campaign-001\experiment-001\attempt_001\pipeline.joblib",
        # Parent-directory traversal
        "../campaign-001/experiment-001/attempt_001/pipeline.joblib",
        "campaign-001/../experiment-001/attempt_001/pipeline.joblib",
        # Current-directory components
        "./campaign-001/experiment-001/attempt_001/pipeline.joblib",
        "campaign-001/./experiment-001/attempt_001/pipeline.joblib",
        # Repeated separators
        "campaign-001//experiment-001/attempt_001/pipeline.joblib",
        # URI schemes
        "file:///campaign-001/experiment-001/attempt_001/pipeline.joblib",
        "https://example.com/campaign-001/experiment-001/attempt_001/pipeline.joblib",
        "s3://bucket/campaign-001/experiment-001/attempt_001/pipeline.joblib",
        # Query strings and fragments
        "campaign-001/experiment-001/attempt_001/pipeline.joblib?v=1",
        "campaign-001/experiment-001/attempt_001/pipeline.joblib#frag",
        # Percent-encoded path components
        "%2e%2e/experiment-001/attempt_001/pipeline.joblib",
        "campaign-001/experiment-001/attempt_001/pipeline%2ejoblib",
        # Null bytes and control characters
        "campaign-001\x00/experiment-001/attempt_001/pipeline.joblib",
        "campaign-001/experiment-001/attempt_001/pipeline.joblib\n",
        "campaign-001/experiment-001/attempt_001/pipeline\t.joblib",
        # Unexpected filenames
        "campaign-001/experiment-001/attempt_001/model.joblib",
        "campaign-001/experiment-001/attempt_001/pipeline.pkl",
        "campaign-001/experiment-001/attempt_001/pipeline.joblib.bak",
        # Campaign / experiment / attempt mismatches
        "campaign-002/experiment-001/attempt_001/pipeline.joblib",
        "campaign-001/experiment-002/attempt_001/pipeline.joblib",
        "campaign-001/experiment-001/attempt_002/pipeline.joblib",
        # Noncanonical attempt formatting
        "campaign-001/experiment-001/attempt_1/pipeline.joblib",
        "campaign-001/experiment-001/attempt_01/pipeline.joblib",
        "campaign-001/experiment-001/attempt_0001/pipeline.joblib",
        # Trailing path separator
        "campaign-001/experiment-001/attempt_001/pipeline.joblib/",
        # Leading or trailing whitespace
        " campaign-001/experiment-001/attempt_001/pipeline.joblib",
        "campaign-001/experiment-001/attempt_001/pipeline.joblib ",
    ],
)
def test_prohibited_and_mismatched_artifact_uris_rejected(bad_uri):
    payload = valid_artifact_payload(attempt=1)
    payload["artifact_uri"] = bad_uri

    with pytest.raises(ValidationError):
        CandidateArtifactReference(**payload)


def test_artifact_reference_and_nested_identity_are_frozen():
    ref = CandidateArtifactReference(**valid_artifact_payload())

    with pytest.raises(ValidationError):
        ref.artifact_id = "artifact-002"

    with pytest.raises(ValidationError):
        ref.identity.run_id = "run-002"


# ---------------------------------------------------------------------------
# D. Cross-reference binding tests
# ---------------------------------------------------------------------------


def test_validate_artifact_identity_binding_accepts_exact_match():
    expected = make_identity()
    ref = CandidateArtifactReference(**valid_artifact_payload())
    validate_artifact_identity_binding(expected, ref)

    expected_initial = make_identity(initial=True)
    ref_initial = CandidateArtifactReference(
        identity=expected_initial,
        artifact_id="artifact-001",
        artifact_uri=canonical_artifact_uri(expected_initial),
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    validate_artifact_identity_binding(expected_initial, ref_initial)


@pytest.mark.parametrize(
    "override",
    [
        {"campaign_id": "campaign-999"},
        {"run_id": "run-999"},
        {"experiment_id": "experiment-999"},
        {"attempt": 2},
    ],
)
def test_validate_artifact_identity_binding_rejects_identity_mismatches(override):
    ref = CandidateArtifactReference(**valid_artifact_payload(attempt=1))
    mismatched_expected = make_identity(**override)

    with pytest.raises(ArtifactIdentityBindingError) as exc_info:
        validate_artifact_identity_binding(mismatched_expected, ref)

    message = str(exc_info.value)
    for raw_val in ("campaign-999", "run-999", "experiment-999", "pipeline.joblib", "campaign-001"):
        assert raw_val not in message


def test_validate_artifact_identity_binding_rejects_corrupted_model_construct_instances():
    valid_expected = make_identity()
    valid_ref = CandidateArtifactReference(**valid_artifact_payload())

    corrupted_expected = CandidateExecutionIdentity.model_construct(
        campaign_id="con",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=0,
    )
    with pytest.raises(ValidationError):
        validate_artifact_identity_binding(corrupted_expected, valid_ref)

    corrupted_initial = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="campaign-001",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=3,
    )
    with pytest.raises(ValidationError):
        validate_artifact_identity_binding(corrupted_initial, valid_ref)

    corrupted_ref = CandidateArtifactReference.model_construct(
        identity=valid_expected,
        artifact_id="artifact-001",
        artifact_uri="../escape/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    with pytest.raises(ValidationError):
        validate_artifact_identity_binding(valid_expected, corrupted_ref)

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
        validate_artifact_identity_binding(valid_expected, corrupted_nested_ref)


def test_validate_artifact_identity_binding_rejects_invalid_model_copy_updates():
    valid_expected = make_identity()
    valid_ref = CandidateArtifactReference(**valid_artifact_payload())

    bad_expected_copy = valid_expected.model_copy(update={"campaign_id": "nul"})
    with pytest.raises(ValidationError):
        validate_artifact_identity_binding(bad_expected_copy, valid_ref)

    bad_ref_copy = valid_ref.model_copy(
        update={"artifact_uri": "campaign-001/experiment-001/attempt_002/pipeline.joblib"}
    )
    with pytest.raises(ValidationError):
        validate_artifact_identity_binding(valid_expected, bad_ref_copy)


def test_validate_artifact_identity_binding_rejects_non_model_inputs_without_leaking_payloads():
    valid_expected = make_identity()
    valid_ref = CandidateArtifactReference(**valid_artifact_payload())

    with pytest.raises(ArtifactIdentityBindingError) as exc_expected:
        validate_artifact_identity_binding({"secret_path": "/restricted/data.csv"}, valid_ref)  # type: ignore[arg-type]
    assert "/restricted/data.csv" not in str(exc_expected.value)

    with pytest.raises(ArtifactIdentityBindingError) as exc_ref:
        validate_artifact_identity_binding(valid_expected, {"secret_path": "/restricted/data.csv"})  # type: ignore[arg-type]
    assert "/restricted/data.csv" not in str(exc_ref.value)


# ---------------------------------------------------------------------------
# E. Serialization round-trip tests
# ---------------------------------------------------------------------------


def test_artifact_reference_json_serialization_round_trip():
    ref = CandidateArtifactReference(**valid_artifact_payload(attempt=2))
    serialized = ref.model_dump_json()
    rehydrated = CandidateArtifactReference.model_validate_json(serialized)

    assert rehydrated == ref
    assert rehydrated.artifact_uri == "campaign-001/experiment-001/attempt_002/pipeline.joblib"
    validate_artifact_identity_binding(ref.identity, rehydrated)
