"""Regression and adversarial tests for FrozenChampion and FrozenBaseline contracts."""

from datetime import datetime, timezone
import json
import math

import pytest
from pydantic import ValidationError

from contracts.artifact import (
    ArtifactIdentityBindingError,
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    canonical_artifact_uri,
)
from contracts.common import SCHEMA_VERSION
from contracts.frozen_candidates import (
    FrozenBaseline,
    FrozenCandidateValidationError,
    FrozenChampion,
    INITIAL_CAMPAIGN_DECISION_THRESHOLD,
    InitialCampaignFrozenBaseline,
    InitialCampaignFrozenChampion,
    validate_baseline_validation_binding,
    validate_champion_released_feedback_binding,
    validate_champion_validation_binding,
    validate_frozen_baseline,
    validate_frozen_candidate_pair,
    validate_frozen_champion,
    validate_initial_campaign_baseline_validation_binding,
    validate_initial_campaign_champion_released_feedback_binding,
    validate_initial_campaign_champion_validation_binding,
    validate_initial_campaign_frozen_baseline,
    validate_initial_campaign_frozen_candidate_pair,
    validate_initial_campaign_frozen_champion,
)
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
    InitialCampaignReleasedValidationFeedback,
    ReleasedValidationFeedback,
)
from contracts.metrics_envelope import (
    InitialCampaignJudgeMetricsEnvelope,
    JudgeMetricsEnvelope,
)


SYNTHETIC_SHA_1 = "1" * 64
SYNTHETIC_SHA_2 = "2" * 64
SYNTHETIC_SHA_3 = "3" * 64
SYNTHETIC_SHA_4 = "4" * 64
SYNTHETIC_SHA_5 = "5" * 64
SYNTHETIC_SHA_6 = "6" * 64
SYNTHETIC_SHA_7 = "7" * 64
SYNTHETIC_SHA_8 = "8" * 64
SYNTHETIC_SHA_9 = "9" * 64
SYNTHETIC_SHA_A = "a" * 64
SYNTHETIC_SHA_B = "b" * 64
SYNTHETIC_SHA_C = "c" * 64
SYNTHETIC_SHA_D = "d" * 64
SYNTHETIC_SHA_E = "e" * 64
SYNTHETIC_SHA_F = "f" * 64

CHAMPION_ALLOWED_FIELDS = frozenset(
    {
        "schema_version",
        "freeze_id",
        "candidate_reference",
        "dataset_fingerprint",
        "training_protocol_version",
        "development_protocol_version",
        "validation_protocol_version",
        "validation_evaluation_id",
        "judge_policy_version",
        "selection_policy_version",
        "decision_threshold",
        "frozen_at_utc",
    }
)

BASELINE_ALLOWED_FIELDS = frozenset(
    {
        "schema_version",
        "baseline_freeze_id",
        "candidate_reference",
        "dataset_fingerprint",
        "training_protocol_version",
        "development_protocol_version",
        "validation_protocol_version",
        "validation_evaluation_id",
        "judge_policy_version",
        "decision_threshold",
        "frozen_at_utc",
    }
)


def _make_identity(
    *,
    campaign_id: str = "camp_synth_01",
    run_id: str = "run_synth_01",
    experiment_id: str = "exp_champ_01",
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


def _make_reference(
    *,
    campaign_id: str = "camp_synth_01",
    run_id: str = "run_synth_01",
    experiment_id: str = "exp_champ_01",
    attempt: int = 1,
    artifact_id: str = "art_champ_01",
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
    cls = InitialCampaignArtifactReference if initial else CandidateArtifactReference
    return cls(
        identity=identity,
        artifact_id=artifact_id,
        artifact_uri=canonical_artifact_uri(identity),
        artifact_sha256=artifact_sha256,
        provenance_sha256=provenance_sha256,
        split_manifest_id=split_manifest_id,
    )


def _make_champion(
    *,
    freeze_id: str = "freeze_champ_01",
    dataset_fingerprint: str = SYNTHETIC_SHA_D,
    training_protocol_version: str = "train_proto_v1",
    development_protocol_version: str = "dev_proto_v1",
    validation_protocol_version: str = "val_proto_v1",
    validation_evaluation_id: str = "eval_champ_01",
    judge_policy_version: str = "policy_v1",
    selection_policy_version: str = "sel_policy_v1",
    decision_threshold: float = 0.5,
    frozen_at_utc: str = "2026-12-16T12:00:00Z",
    campaign_id: str = "camp_synth_01",
    run_id: str = "run_synth_01",
    experiment_id: str = "exp_champ_01",
    attempt: int = 1,
    artifact_id: str = "art_champ_01",
    artifact_sha256: str = SYNTHETIC_SHA_A,
    provenance_sha256: str = SYNTHETIC_SHA_B,
    split_manifest_id: str = SYNTHETIC_SHA_C,
    initial: bool = False,
) -> FrozenChampion:
    ref = _make_reference(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
        artifact_id=artifact_id,
        artifact_sha256=artifact_sha256,
        provenance_sha256=provenance_sha256,
        split_manifest_id=split_manifest_id,
        initial=initial,
    )
    cls = InitialCampaignFrozenChampion if initial else FrozenChampion
    return cls(
        schema_version=SCHEMA_VERSION,
        freeze_id=freeze_id,
        candidate_reference=ref,
        dataset_fingerprint=dataset_fingerprint,
        training_protocol_version=training_protocol_version,
        development_protocol_version=development_protocol_version,
        validation_protocol_version=validation_protocol_version,
        validation_evaluation_id=validation_evaluation_id,
        judge_policy_version=judge_policy_version,
        selection_policy_version=selection_policy_version,
        decision_threshold=decision_threshold,
        frozen_at_utc=frozen_at_utc,
    )


def _make_baseline(
    *,
    baseline_freeze_id: str = "freeze_base_01",
    dataset_fingerprint: str = SYNTHETIC_SHA_D,
    training_protocol_version: str = "train_proto_v1",
    development_protocol_version: str = "dev_proto_v1",
    validation_protocol_version: str = "val_proto_v1",
    validation_evaluation_id: str = "eval_base_01",
    judge_policy_version: str = "policy_v1",
    decision_threshold: float = 0.5,
    frozen_at_utc: str = "2026-12-16T11:55:00Z",
    campaign_id: str = "camp_synth_01",
    run_id: str = "run_synth_01",
    experiment_id: str = "exp_dummy_00",
    attempt: int = 1,
    artifact_id: str = "art_base_01",
    artifact_sha256: str = SYNTHETIC_SHA_1,
    provenance_sha256: str = SYNTHETIC_SHA_2,
    split_manifest_id: str = SYNTHETIC_SHA_C,
    initial: bool = False,
) -> FrozenBaseline:
    ref = _make_reference(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
        artifact_id=artifact_id,
        artifact_sha256=artifact_sha256,
        provenance_sha256=provenance_sha256,
        split_manifest_id=split_manifest_id,
        initial=initial,
    )
    cls = InitialCampaignFrozenBaseline if initial else FrozenBaseline
    return cls(
        schema_version=SCHEMA_VERSION,
        baseline_freeze_id=baseline_freeze_id,
        candidate_reference=ref,
        dataset_fingerprint=dataset_fingerprint,
        training_protocol_version=training_protocol_version,
        development_protocol_version=development_protocol_version,
        validation_protocol_version=validation_protocol_version,
        validation_evaluation_id=validation_evaluation_id,
        judge_policy_version=judge_policy_version,
        decision_threshold=decision_threshold,
        frozen_at_utc=frozen_at_utc,
    )


def _make_private_feedback(
    *,
    evaluation_id: str = "eval_champ_01",
    evaluation_protocol_version: str = "val_proto_v1",
    judge_policy_version: str = "policy_v1",
    execution_status: str = "COMPLETED",
    verdict: str = "PASS",
    eligible_for_champion_selection: bool = True,
    include_metrics: bool = True,
    audit_reference: str = "audit_synth_01",
    campaign_id: str = "camp_synth_01",
    run_id: str = "run_synth_01",
    experiment_id: str = "exp_champ_01",
    attempt: int = 1,
    artifact_id: str = "art_champ_01",
    artifact_sha256: str = SYNTHETIC_SHA_A,
    provenance_sha256: str = SYNTHETIC_SHA_B,
    split_manifest_id: str = SYNTHETIC_SHA_C,
    initial: bool = False,
) -> JudgeFeedback:
    ref = _make_reference(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
        artifact_id=artifact_id,
        artifact_sha256=artifact_sha256,
        provenance_sha256=provenance_sha256,
        split_manifest_id=split_manifest_id,
        initial=initial,
    )
    env_cls = InitialCampaignJudgeMetricsEnvelope if initial else JudgeMetricsEnvelope
    metrics_envelope = (
        env_cls(
            schema_version=SCHEMA_VERSION,
            evaluation_id=evaluation_id,
            candidate_reference=ref,
            evaluation_scope="VALIDATION",
            evaluation_protocol_version=evaluation_protocol_version,
            evaluation_dataset_identity=SYNTHETIC_SHA_E,
            judge_policy_version=judge_policy_version,
            metrics_report_sha256=SYNTHETIC_SHA_F,
        )
        if include_metrics
        else None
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


def _make_released_feedback(
    *,
    evaluation_id: str = "eval_champ_01",
    evaluation_protocol_version: str = "val_proto_v1",
    judge_policy_version: str = "policy_v1",
    execution_status: str = "COMPLETED",
    verdict: str = "PASS",
    eligible_for_champion_selection: bool = True,
    audit_reference: str = "audit_synth_01",
    campaign_id: str = "camp_synth_01",
    run_id: str = "run_synth_01",
    experiment_id: str = "exp_champ_01",
    attempt: int = 1,
    artifact_id: str = "art_champ_01",
    artifact_sha256: str = SYNTHETIC_SHA_A,
    provenance_sha256: str = SYNTHETIC_SHA_B,
    split_manifest_id: str = SYNTHETIC_SHA_C,
    initial: bool = False,
) -> ReleasedValidationFeedback:
    ref = _make_reference(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
        artifact_id=artifact_id,
        artifact_sha256=artifact_sha256,
        provenance_sha256=provenance_sha256,
        split_manifest_id=split_manifest_id,
        initial=initial,
    )
    rel_cls = (
        InitialCampaignReleasedValidationFeedback
        if initial
        else ReleasedValidationFeedback
    )
    return rel_cls(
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


# ---------------------------------------------------------------------------
# Category A — Valid FrozenChampion
# ---------------------------------------------------------------------------


def test_category_a_valid_frozen_champion_roundtrip_and_immutability() -> None:
    """Valid general FrozenChampion verifies defaults, lineage, threshold, timestamp, JSON round trip, and immutability."""
    ref = _make_reference(attempt=10000)
    champ = FrozenChampion(
        freeze_id="freeze_champ_10000",
        candidate_reference=ref,
        dataset_fingerprint=SYNTHETIC_SHA_D,
        training_protocol_version="train_proto_v1",
        development_protocol_version="dev_proto_v1",
        validation_protocol_version="val_proto_v1",
        validation_evaluation_id="eval_champ_10000",
        judge_policy_version="policy_v1",
        selection_policy_version="sel_policy_v1",
        decision_threshold=0.35,
        frozen_at_utc="2026-12-16T12:00:00Z",
    )
    assert champ.schema_version == "1.0.0"
    assert champ.candidate_reference.identity.attempt == 10000
    assert champ.decision_threshold == 0.35
    assert champ.frozen_at_utc == "2026-12-16T12:00:00Z"
    assert set(champ.model_dump().keys()) == CHAMPION_ALLOWED_FIELDS
    assert validate_frozen_champion(champ) == champ

    restored = FrozenChampion.model_validate_json(champ.model_dump_json())
    assert restored == champ

    with pytest.raises(ValidationError):
        champ.decision_threshold = 0.6  # type: ignore[misc]
    with pytest.raises(ValidationError):
        champ.candidate_reference.artifact_id = "other"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        champ.candidate_reference.identity.attempt = 2  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Category B — Invalid FrozenChampion
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_field",
    sorted(CHAMPION_ALLOWED_FIELDS - {"schema_version"}),
)
def test_category_b_champion_rejects_missing_required_fields(
    missing_field: str,
) -> None:
    """All 11 non-default FrozenChampion fields are strictly required."""
    payload = _make_champion().model_dump()
    del payload[missing_field]
    with pytest.raises(ValidationError):
        FrozenChampion.model_validate(payload)


@pytest.mark.parametrize("bad_version", ["2.0.0", "1.0", "", "v1.0.0", 100, None])
def test_category_b_champion_rejects_invalid_schema_version(
    bad_version: object,
) -> None:
    """Unsupported schema_version values fail closed on FrozenChampion."""
    payload = _make_champion().model_dump()
    payload["schema_version"] = bad_version
    with pytest.raises(ValidationError):
        FrozenChampion.model_validate(payload)


@pytest.mark.parametrize(
    "id_field",
    [
        "freeze_id",
        "training_protocol_version",
        "development_protocol_version",
        "validation_protocol_version",
        "validation_evaluation_id",
        "judge_policy_version",
        "selection_policy_version",
    ],
)
@pytest.mark.parametrize("bad_id", ["", "UPPER_ID", "bad id", "con", "nul", 123, None])
def test_category_b_champion_rejects_invalid_portable_identifiers(
    id_field: str,
    bad_id: object,
) -> None:
    """Every PortableId field on FrozenChampion rejects invalid characters, empty, reserved names, and non-strings."""
    payload = _make_champion().model_dump()
    payload[id_field] = bad_id
    with pytest.raises(ValidationError):
        FrozenChampion.model_validate(payload)


@pytest.mark.parametrize(
    "bad_digest",
    ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "not_sha256", 123, None],
)
def test_category_b_champion_rejects_invalid_dataset_fingerprint(
    bad_digest: object,
) -> None:
    """dataset_fingerprint requires strict 64-character lowercase SHA-256 hex."""
    payload = _make_champion().model_dump()
    payload["dataset_fingerprint"] = bad_digest
    with pytest.raises(ValidationError):
        FrozenChampion.model_validate(payload)


def test_category_b_champion_rejects_corrupted_lineage_and_non_model_inputs() -> None:
    """Corrupted nested candidate_reference or identity fails revalidation; non-model inputs raise controlled errors."""
    bad_ident = CandidateExecutionIdentity.model_construct(
        campaign_id="con",
        run_id="run_synth_01",
        experiment_id="exp_champ_01",
        attempt=1,
    )
    bad_ref = CandidateArtifactReference.model_construct(
        identity=bad_ident,
        artifact_id="art_champ_01",
        artifact_uri="camp_synth_01/exp_champ_01/attempt_001/pipeline.joblib",
        artifact_sha256=SYNTHETIC_SHA_A,
        provenance_sha256=SYNTHETIC_SHA_B,
        split_manifest_id=SYNTHETIC_SHA_C,
    )
    bad_champ = FrozenChampion.model_construct(
        schema_version=SCHEMA_VERSION,
        freeze_id="freeze_champ_01",
        candidate_reference=bad_ref,
        dataset_fingerprint=SYNTHETIC_SHA_D,
        training_protocol_version="train_proto_v1",
        development_protocol_version="dev_proto_v1",
        validation_protocol_version="val_proto_v1",
        validation_evaluation_id="eval_champ_01",
        judge_policy_version="policy_v1",
        selection_policy_version="sel_policy_v1",
        decision_threshold=0.5,
        frozen_at_utc="2026-12-16T12:00:00Z",
    )
    with pytest.raises((ValidationError, ArtifactIdentityBindingError)):
        validate_frozen_champion(bad_champ)

    bad_uri_ref = _make_reference().model_copy(
        update={"artifact_uri": "camp_synth_01/exp_champ_01/attempt_999/pipeline.joblib"}
    )
    bad_uri_champ = _make_champion().model_copy(
        update={"candidate_reference": bad_uri_ref}
    )
    with pytest.raises((ValidationError, ArtifactIdentityBindingError)):
        validate_frozen_champion(bad_uri_champ)

    secret_marker = "secret-champ-nonmodel"
    with pytest.raises(FrozenCandidateValidationError) as exc_info:
        validate_frozen_champion({"secret": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Category C — FrozenBaseline
# ---------------------------------------------------------------------------


def test_category_c_valid_frozen_baseline_roundtrip_and_immutability() -> None:
    """Valid general FrozenBaseline verifies defaults, lineage, JSON round trip, and immutability."""
    ref = _make_reference(
        experiment_id="exp_dummy_00",
        attempt=10000,
        artifact_id="art_base_10000",
        artifact_sha256=SYNTHETIC_SHA_1,
        provenance_sha256=SYNTHETIC_SHA_2,
    )
    baseline = FrozenBaseline(
        baseline_freeze_id="freeze_base_10000",
        candidate_reference=ref,
        dataset_fingerprint=SYNTHETIC_SHA_D,
        training_protocol_version="train_proto_v1",
        development_protocol_version="dev_proto_v1",
        validation_protocol_version="val_proto_v1",
        validation_evaluation_id="eval_base_10000",
        judge_policy_version="policy_v1",
        decision_threshold=0.2,
        frozen_at_utc="2026-12-16T12:00:00Z",
    )
    assert baseline.schema_version == "1.0.0"
    assert baseline.candidate_reference.identity.attempt == 10000
    assert set(baseline.model_dump().keys()) == BASELINE_ALLOWED_FIELDS
    assert validate_frozen_baseline(baseline) == baseline

    # Valid structure does not encode model role or dummy baseline proof
    assert not hasattr(baseline, "model_name")
    assert not hasattr(baseline, "eligible_for_champion_selection")

    restored = FrozenBaseline.model_validate_json(baseline.model_dump_json())
    assert restored == baseline

    with pytest.raises(ValidationError):
        baseline.baseline_freeze_id = "other_base"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        baseline.candidate_reference.identity.attempt = 2  # type: ignore[misc]


@pytest.mark.parametrize(
    "missing_field",
    sorted(BASELINE_ALLOWED_FIELDS - {"schema_version"}),
)
def test_category_c_baseline_rejects_missing_required_fields(
    missing_field: str,
) -> None:
    """All 10 non-default FrozenBaseline fields are strictly required."""
    payload = _make_baseline().model_dump()
    del payload[missing_field]
    with pytest.raises(ValidationError):
        FrozenBaseline.model_validate(payload)


@pytest.mark.parametrize(
    ("extra_field", "extra_value"),
    [
        ("eligible_for_champion_selection", False),
        ("eligible_for_champion_selection", True),
        ("selection_policy_version", "sel_policy_v1"),
        ("model_name", "dummy_prior"),
        ("model_role", "DUMMY_BASELINE"),
        ("is_dummy", True),
        ("dummy_baseline", True),
        ("freeze_authorized", True),
    ],
)
def test_category_c_baseline_rejects_eligibility_and_role_overrides(
    extra_field: str,
    extra_value: object,
) -> None:
    """FrozenBaseline forbids eligible_for_champion_selection and caller-supplied model-role claims."""
    payload = _make_baseline().model_dump()
    payload[extra_field] = extra_value
    with pytest.raises(ValidationError):
        FrozenBaseline.model_validate(payload)


def test_category_c_baseline_rejects_corrupted_ref_invalid_ids_and_non_model() -> None:
    """Invalid baseline identifiers, corrupted nested ref, and non-model helper inputs fail closed."""
    payload = _make_baseline().model_dump()
    payload["baseline_freeze_id"] = "INVALID_UPPER"
    with pytest.raises(ValidationError):
        FrozenBaseline.model_validate(payload)

    bad_ident = CandidateExecutionIdentity.model_construct(
        campaign_id="nul",
        run_id="run_synth_01",
        experiment_id="exp_dummy_00",
        attempt=1,
    )
    bad_ref = CandidateArtifactReference.model_construct(
        identity=bad_ident,
        artifact_id="art_base_01",
        artifact_uri="camp_synth_01/exp_dummy_00/attempt_001/pipeline.joblib",
        artifact_sha256=SYNTHETIC_SHA_1,
        provenance_sha256=SYNTHETIC_SHA_2,
        split_manifest_id=SYNTHETIC_SHA_C,
    )
    bad_baseline = FrozenBaseline.model_construct(
        schema_version=SCHEMA_VERSION,
        baseline_freeze_id="freeze_base_01",
        candidate_reference=bad_ref,
        dataset_fingerprint=SYNTHETIC_SHA_D,
        training_protocol_version="train_proto_v1",
        development_protocol_version="dev_proto_v1",
        validation_protocol_version="val_proto_v1",
        validation_evaluation_id="eval_base_01",
        judge_policy_version="policy_v1",
        decision_threshold=0.5,
        frozen_at_utc="2026-12-16T12:00:00Z",
    )
    with pytest.raises((ValidationError, ArtifactIdentityBindingError)):
        validate_frozen_baseline(bad_baseline)

    secret_marker = "secret-baseline-nonmodel"
    with pytest.raises(FrozenCandidateValidationError) as exc_info:
        validate_frozen_baseline({"secret": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Category D — UTC timestamp validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "valid_ts",
    [
        "2026-12-16T12:00:00Z",
        "2026-01-01T00:00:00Z",
        "2026-12-31T23:59:59Z",
        "2024-02-29T12:34:56Z",
        "2099-01-01T00:00:00Z",
    ],
)
def test_category_d_valid_utc_timestamps_python_and_json(valid_ts: str) -> None:
    """Canonical Gregorian UTC timestamps validate cleanly in Python and JSON modes for both contracts."""
    champ = _make_champion(frozen_at_utc=valid_ts)
    base = _make_baseline(frozen_at_utc=valid_ts)
    assert champ.frozen_at_utc == valid_ts
    assert base.frozen_at_utc == valid_ts
    assert FrozenChampion.model_validate_json(champ.model_dump_json()) == champ
    assert FrozenBaseline.model_validate_json(base.model_dump_json()) == base


@pytest.mark.parametrize(
    "bad_ts",
    [
        "2026-13-01T00:00:00Z",
        "2026-00-01T00:00:00Z",
        "2026-04-31T00:00:00Z",
        "2025-02-29T00:00:00Z",
        "1900-02-29T00:00:00Z",
        "2026-12-16T24:00:00Z",
        "2026-12-16T12:60:00Z",
        "2026-12-16T23:59:60Z",
        "2026-12-16T12:00:00",
        "2026-12-16T12:00:00z",
        "2026-12-16 12:00:00Z",
        "2026-12-16T12:00:00+00:00",
        "2026-12-16T12:00:00-05:00",
        "2026-12-16T12:00:00.000Z",
        "2026-12-16",
        "2026-2-16T12:00:00Z",
        "2026-12-6T12:00:00Z",
        "2026-12-16T2:00:00Z",
        " 2026-12-16T12:00:00Z",
        "2026-12-16T12:00:00Z ",
    ],
)
def test_category_d_rejects_invalid_timestamp_strings_python_and_json(
    bad_ts: str,
) -> None:
    """Malformed, non-UTC, offset, fractional, leap-second, and invalid calendar timestamps fail in Python and JSON."""
    champ_payload = _make_champion().model_dump()
    champ_payload["frozen_at_utc"] = bad_ts
    with pytest.raises(ValidationError):
        FrozenChampion.model_validate(champ_payload)
    with pytest.raises(ValidationError):
        FrozenChampion.model_validate_json(json.dumps(champ_payload))

    base_payload = _make_baseline().model_dump()
    base_payload["frozen_at_utc"] = bad_ts
    with pytest.raises(ValidationError):
        FrozenBaseline.model_validate(base_payload)
    with pytest.raises(ValidationError):
        FrozenBaseline.model_validate_json(json.dumps(base_payload))


def test_category_d_rejects_non_string_timestamps_datetime_int_and_null() -> None:
    """datetime objects, integers, and nulls are rejected in Python and JSON modes."""
    dt_obj = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
    for cls, builder in (
        (FrozenChampion, _make_champion),
        (FrozenBaseline, _make_baseline),
    ):
        payload = builder().model_dump()
        for bad_python in (dt_obj, 1700000000, None):
            mut = dict(payload)
            mut["frozen_at_utc"] = bad_python
            with pytest.raises(ValidationError):
                cls.model_validate(mut)

        for bad_json in (1700000000, None):
            mut = dict(payload)
            mut["frozen_at_utc"] = bad_json
            with pytest.raises(ValidationError):
                cls.model_validate_json(json.dumps(mut))


# ---------------------------------------------------------------------------
# Category E — Decision threshold enforcement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("threshold", [0.0, 0.25, 0.5, 0.75, 1.0])
def test_category_e_general_contracts_accept_valid_thresholds(threshold: float) -> None:
    """General FrozenChampion and FrozenBaseline accept finite Probability bounds [0.0, 1.0]."""
    assert _make_champion(decision_threshold=threshold).decision_threshold == threshold
    assert _make_baseline(decision_threshold=threshold).decision_threshold == threshold


@pytest.mark.parametrize(
    "bad_threshold",
    [
        True,
        False,
        "0.5",
        "0.0",
        float("nan"),
        float("inf"),
        float("-inf"),
        -0.0001,
        1.0001,
        -1.0,
    ],
)
def test_category_e_general_contracts_reject_invalid_thresholds(
    bad_threshold: object,
) -> None:
    """Booleans, strings, non-finite floats, and out-of-range thresholds fail closed."""
    champ_payload = _make_champion().model_dump()
    champ_payload["decision_threshold"] = bad_threshold
    with pytest.raises(ValidationError):
        FrozenChampion.model_validate(champ_payload)

    base_payload = _make_baseline().model_dump()
    base_payload["decision_threshold"] = bad_threshold
    with pytest.raises(ValidationError):
        FrozenBaseline.model_validate(base_payload)


def test_category_e_initial_campaign_enforces_exact_half_without_tolerance() -> None:
    """InitialCampaign* freeze models accept exact 0.5 and reject any adjacent float without tolerance."""
    init_champ = _make_champion(decision_threshold=INITIAL_CAMPAIGN_DECISION_THRESHOLD, initial=True)
    init_base = _make_baseline(decision_threshold=INITIAL_CAMPAIGN_DECISION_THRESHOLD, initial=True)
    assert init_champ.decision_threshold == 0.5
    assert init_base.decision_threshold == 0.5

    adjacent_values = [
        0.0,
        0.25,
        0.75,
        1.0,
        math.nextafter(0.5, 1.0),
        math.nextafter(0.5, 0.0),
        0.5 + 1e-9,
        0.5 - 1e-9,
    ]
    for bad_initial_threshold in adjacent_values:
        with pytest.raises(ValidationError):
            _make_champion(decision_threshold=bad_initial_threshold, initial=True)
        with pytest.raises(ValidationError):
            _make_baseline(decision_threshold=bad_initial_threshold, initial=True)


# ---------------------------------------------------------------------------
# Category F — Initial campaign specialization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2])
def test_category_f_initial_campaign_accepts_attempts_1_and_2(attempt: int) -> None:
    """InitialCampaignFrozenChampion and InitialCampaignFrozenBaseline accept attempts 1 and 2."""
    init_champ = _make_champion(attempt=attempt, decision_threshold=0.5, initial=True)
    init_base = _make_baseline(attempt=attempt, decision_threshold=0.5, initial=True)

    assert isinstance(
        validate_initial_campaign_frozen_champion(init_champ),
        InitialCampaignFrozenChampion,
    )
    assert isinstance(
        validate_initial_campaign_frozen_baseline(init_base),
        InitialCampaignFrozenBaseline,
    )
    assert type(validate_frozen_champion(init_champ)) is InitialCampaignFrozenChampion
    assert type(validate_frozen_baseline(init_base)) is InitialCampaignFrozenBaseline


@pytest.mark.parametrize("attempt", [3, 10000])
def test_category_f_initial_campaign_rejects_attempts_3_and_10000_while_general_accepts(
    attempt: int,
) -> None:
    """Attempts 3 and 10000 pass general freeze contracts and fail initial-campaign bounds."""
    gen_champ = _make_champion(attempt=attempt, decision_threshold=0.5, initial=False)
    gen_base = _make_baseline(attempt=attempt, decision_threshold=0.5, initial=False)

    assert validate_frozen_champion(gen_champ) == gen_champ
    assert validate_frozen_baseline(gen_base) == gen_base

    with pytest.raises(ValidationError):
        InitialCampaignFrozenChampion.model_validate(gen_champ)
    with pytest.raises(ValidationError):
        InitialCampaignFrozenBaseline.model_validate(gen_base)
    with pytest.raises(ValidationError):
        validate_initial_campaign_frozen_champion(gen_champ)
    with pytest.raises(ValidationError):
        validate_initial_campaign_frozen_baseline(gen_base)


def test_category_f_general_to_initial_conversion_and_corrupted_widening_guards() -> None:
    """Validated general-to-initial conversion, widening guards, nested corruption, and JSON type erasure."""
    # Valid general-to-initial conversion
    gen_champ_valid = _make_champion(attempt=2, decision_threshold=0.5, initial=False)
    gen_base_valid = _make_baseline(attempt=2, decision_threshold=0.5, initial=False)
    init_champ = InitialCampaignFrozenChampion.model_validate(gen_champ_valid)
    init_base = InitialCampaignFrozenBaseline.model_validate(gen_base_valid)
    assert type(init_champ) is InitialCampaignFrozenChampion
    assert type(init_base) is InitialCampaignFrozenBaseline

    # Invalid general-to-initial conversion (threshold != 0.5)
    gen_champ_bad_thresh = _make_champion(attempt=1, decision_threshold=0.4, initial=False)
    gen_base_bad_thresh = _make_baseline(attempt=1, decision_threshold=0.6, initial=False)
    with pytest.raises(ValidationError):
        InitialCampaignFrozenChampion.model_validate(gen_champ_bad_thresh)
    with pytest.raises(ValidationError):
        InitialCampaignFrozenBaseline.model_validate(gen_base_bad_thresh)

    # Corrupted specialized instances cannot widen through general models or validators
    bad_init_ident = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="camp_synth_01",
        run_id="run_synth_01",
        experiment_id="exp_champ_01",
        attempt=3,
    )
    bad_init_ref = InitialCampaignArtifactReference.model_construct(
        identity=bad_init_ident,
        artifact_id="art_champ_01",
        artifact_uri="camp_synth_01/exp_champ_01/attempt_003/pipeline.joblib",
        artifact_sha256=SYNTHETIC_SHA_A,
        provenance_sha256=SYNTHETIC_SHA_B,
        split_manifest_id=SYNTHETIC_SHA_C,
    )
    bad_init_champ = InitialCampaignFrozenChampion.model_construct(
        schema_version=SCHEMA_VERSION,
        freeze_id="freeze_champ_01",
        candidate_reference=bad_init_ref,
        dataset_fingerprint=SYNTHETIC_SHA_D,
        training_protocol_version="train_proto_v1",
        development_protocol_version="dev_proto_v1",
        validation_protocol_version="val_proto_v1",
        validation_evaluation_id="eval_champ_01",
        judge_policy_version="policy_v1",
        selection_policy_version="sel_policy_v1",
        decision_threshold=0.75,
        frozen_at_utc="2026-12-16T12:00:00Z",
    )
    bad_init_base = InitialCampaignFrozenBaseline.model_construct(
        schema_version=SCHEMA_VERSION,
        baseline_freeze_id="freeze_base_01",
        candidate_reference=bad_init_ref,
        dataset_fingerprint=SYNTHETIC_SHA_D,
        training_protocol_version="train_proto_v1",
        development_protocol_version="dev_proto_v1",
        validation_protocol_version="val_proto_v1",
        validation_evaluation_id="eval_base_01",
        judge_policy_version="policy_v1",
        decision_threshold=0.75,
        frozen_at_utc="2026-12-16T12:00:00Z",
    )

    with pytest.raises(ValidationError):
        FrozenChampion.model_validate(bad_init_champ)
    with pytest.raises(ValidationError):
        validate_frozen_champion(bad_init_champ)
    with pytest.raises(ValidationError):
        FrozenBaseline.model_validate(bad_init_base)
    with pytest.raises(ValidationError):
        validate_frozen_baseline(bad_init_base)

    # Specialized artifact reference nested inside general parent cannot widen if corrupted
    with pytest.raises(ValidationError):
        FrozenChampion.model_validate(
            {**_make_champion().model_dump(), "candidate_reference": bad_init_ref}
        )
    with pytest.raises(ValidationError):
        FrozenBaseline.model_validate(
            {**_make_baseline().model_dump(), "candidate_reference": bad_init_ref}
        )

    # JSON reconstruction and JSON type erasure
    champ_init_json = init_champ.model_dump_json()
    base_init_json = init_base.model_dump_json()
    assert InitialCampaignFrozenChampion.model_validate_json(champ_init_json) == init_champ
    assert InitialCampaignFrozenBaseline.model_validate_json(base_init_json) == init_base
    # Deserializing JSON through general class erases Python subclass type
    assert type(FrozenChampion.model_validate_json(champ_init_json)) is FrozenChampion
    assert type(FrozenBaseline.model_validate_json(base_init_json)) is FrozenBaseline

    for attempt_bad in (3, 10000):
        c_json = _make_champion(attempt=attempt_bad, decision_threshold=0.5).model_dump_json()
        b_json = _make_baseline(attempt=attempt_bad, decision_threshold=0.5).model_dump_json()
        with pytest.raises(ValidationError):
            InitialCampaignFrozenChampion.model_validate_json(c_json)
        with pytest.raises(ValidationError):
            InitialCampaignFrozenBaseline.model_validate_json(b_json)

    for thresh_bad in (0.4, math.nextafter(0.5, 1.0)):
        c_json = _make_champion(attempt=1, decision_threshold=thresh_bad).model_dump_json()
        b_json = _make_baseline(attempt=1, decision_threshold=thresh_bad).model_dump_json()
        with pytest.raises(ValidationError):
            InitialCampaignFrozenChampion.model_validate_json(c_json)
        with pytest.raises(ValidationError):
            InitialCampaignFrozenBaseline.model_validate_json(b_json)

    with pytest.raises(FrozenCandidateValidationError):
        validate_initial_campaign_frozen_champion("bad")  # type: ignore[arg-type]
    with pytest.raises(FrozenCandidateValidationError):
        validate_initial_campaign_frozen_baseline("bad")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Category G — Champion validation correspondence
# ---------------------------------------------------------------------------


def test_category_g_valid_champion_validation_binding_general_and_initial() -> None:
    """General and initial champions bind cleanly to matching eligible PASS JudgeFeedback."""
    champ = _make_champion(attempt=3, decision_threshold=0.4)
    fb = _make_private_feedback(attempt=3)
    assert validate_champion_validation_binding(champ, fb) is None

    init_champ = _make_champion(attempt=1, decision_threshold=0.5, initial=True)
    init_fb = _make_private_feedback(attempt=1, initial=True)
    assert validate_initial_campaign_champion_validation_binding(init_champ, init_fb) is None


@pytest.mark.parametrize(
    "fb_override",
    [
        {"campaign_id": "camp_other"},
        {"run_id": "run_other"},
        {"experiment_id": "exp_other"},
        {"attempt": 2},
        {"artifact_id": "art_other"},
        {"artifact_sha256": SYNTHETIC_SHA_9},
        {"provenance_sha256": SYNTHETIC_SHA_8},
        {"split_manifest_id": SYNTHETIC_SHA_7},
        {"evaluation_id": "eval_other"},
        {"evaluation_protocol_version": "val_proto_v99"},
        {"judge_policy_version": "policy_v99"},
    ],
)
def test_category_g_champion_binding_rejects_every_shared_field_mismatch(
    fb_override: dict[str, object],
) -> None:
    """Individually valid FrozenChampion and JudgeFeedback fail binding on any shared-field mismatch."""
    champ = _make_champion()
    fb = _make_private_feedback(**fb_override)  # type: ignore[arg-type]
    with pytest.raises(FrozenCandidateValidationError):
        validate_champion_validation_binding(champ, fb)


@pytest.mark.parametrize(
    "fb_state",
    [
        {"execution_status": "COMPLETED", "verdict": "FAIL", "eligible_for_champion_selection": False},
        {"execution_status": "COMPLETED", "verdict": "INCONCLUSIVE", "eligible_for_champion_selection": False},
        {"execution_status": "COMPLETED", "verdict": "PASS", "eligible_for_champion_selection": False},
        {"execution_status": "REJECTED", "verdict": "FAIL", "eligible_for_champion_selection": False, "include_metrics": False},
        {"execution_status": "FAILED", "verdict": "INCONCLUSIVE", "eligible_for_champion_selection": False},
    ],
)
def test_category_g_champion_binding_rejects_ineligible_or_non_pass_feedback(
    fb_state: dict[str, object],
) -> None:
    """Valid non-PASS, non-COMPLETED, or PASS+ineligible feedback fails champion binding."""
    champ = _make_champion()
    fb = _make_private_feedback(**fb_state)  # type: ignore[arg-type]
    with pytest.raises(FrozenCandidateValidationError):
        validate_champion_validation_binding(champ, fb)


def test_category_g_champion_binding_rejects_corrupted_models_and_non_model_inputs() -> None:
    """Corrupted models raise ValidationError/ArtifactIdentityBindingError; wrong types raise non-leaking errors."""
    champ = _make_champion()
    fb = _make_private_feedback()

    # Mismatched schema_version and evaluation_scope via model_construct
    bad_schema_fb = fb.model_copy(update={"schema_version": "2.0.0"})
    with pytest.raises(ValidationError):
        validate_champion_validation_binding(champ, bad_schema_fb)

    bad_scope_fb = fb.model_copy(update={"evaluation_scope": "FINAL"})
    with pytest.raises(ValidationError):
        validate_champion_validation_binding(champ, bad_scope_fb)

    bad_uri_ref = fb.candidate_reference.model_copy(
        update={"artifact_uri": "camp_synth_01/exp_champ_01/attempt_999/pipeline.joblib"}
    )
    bad_uri_fb = fb.model_copy(update={"candidate_reference": bad_uri_ref})
    with pytest.raises(ValidationError):
        validate_champion_validation_binding(champ, bad_uri_fb)

    bad_env = fb.metrics_envelope.model_copy(update={"schema_version": "2.0.0"})  # type: ignore[union-attr]
    bad_env_fb = fb.model_copy(update={"metrics_envelope": bad_env})
    with pytest.raises(ValidationError):
        validate_champion_validation_binding(champ, bad_env_fb)

    secret_marker = "secret-champ-bind-leak"
    with pytest.raises(FrozenCandidateValidationError) as exc1:
        validate_champion_validation_binding({"bad": secret_marker}, fb)  # type: ignore[arg-type]
    assert secret_marker not in str(exc1.value)

    with pytest.raises(FrozenCandidateValidationError) as exc2:
        validate_champion_validation_binding(champ, {"bad": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc2.value)


# ---------------------------------------------------------------------------
# Category H — Baseline validation correspondence
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("verdict", ["PASS", "FAIL", "INCONCLUSIVE"])
def test_category_h_valid_baseline_validation_binding_all_verdicts(verdict: str) -> None:
    """Completed baseline with metrics and eligible=False binds across PASS, FAIL, and INCONCLUSIVE verdicts."""
    base = _make_baseline()
    fb = _make_private_feedback(
        evaluation_id=base.validation_evaluation_id,
        experiment_id="exp_dummy_00",
        artifact_id="art_base_01",
        artifact_sha256=SYNTHETIC_SHA_1,
        provenance_sha256=SYNTHETIC_SHA_2,
        execution_status="COMPLETED",
        verdict=verdict,
        eligible_for_champion_selection=False,
        include_metrics=True,
    )
    assert validate_baseline_validation_binding(base, fb) is None

    init_base = _make_baseline(initial=True)
    init_fb = _make_private_feedback(
        evaluation_id=init_base.validation_evaluation_id,
        experiment_id="exp_dummy_00",
        artifact_id="art_base_01",
        artifact_sha256=SYNTHETIC_SHA_1,
        provenance_sha256=SYNTHETIC_SHA_2,
        execution_status="COMPLETED",
        verdict=verdict,
        eligible_for_champion_selection=False,
        include_metrics=True,
        initial=True,
    )
    assert validate_initial_campaign_baseline_validation_binding(init_base, init_fb) is None


@pytest.mark.parametrize(
    "bad_fb_state",
    [
        {"execution_status": "REJECTED", "verdict": "FAIL", "eligible_for_champion_selection": False, "include_metrics": False},
        {"execution_status": "FAILED", "verdict": "FAIL", "eligible_for_champion_selection": False, "include_metrics": True},
        {"execution_status": "COMPLETED", "verdict": "FAIL", "eligible_for_champion_selection": False, "include_metrics": False},
        {"execution_status": "COMPLETED", "verdict": "PASS", "eligible_for_champion_selection": True, "include_metrics": True},
    ],
)
def test_category_h_baseline_binding_rejects_rejected_failed_no_metrics_and_eligible(
    bad_fb_state: dict[str, object],
) -> None:
    """Baseline binding rejects REJECTED, FAILED, missing metrics_envelope, and eligible=True."""
    base = _make_baseline()
    fb = _make_private_feedback(
        evaluation_id=base.validation_evaluation_id,
        experiment_id="exp_dummy_00",
        artifact_id="art_base_01",
        artifact_sha256=SYNTHETIC_SHA_1,
        provenance_sha256=SYNTHETIC_SHA_2,
        **bad_fb_state,  # type: ignore[arg-type]
    )
    with pytest.raises(FrozenCandidateValidationError):
        validate_baseline_validation_binding(base, fb)


@pytest.mark.parametrize(
    "fb_override",
    [
        {"evaluation_id": "eval_base_mismatch"},
        {"campaign_id": "camp_other"},
        {"run_id": "run_other"},
        {"experiment_id": "exp_other"},
        {"attempt": 2},
        {"artifact_id": "art_other"},
        {"artifact_sha256": SYNTHETIC_SHA_9},
        {"provenance_sha256": SYNTHETIC_SHA_8},
        {"split_manifest_id": SYNTHETIC_SHA_7},
        {"evaluation_protocol_version": "val_proto_v99"},
        {"judge_policy_version": "policy_v99"},
    ],
)
def test_category_h_baseline_binding_rejects_mismatched_fields(
    fb_override: dict[str, object],
) -> None:
    """Any shared identity, evaluation, artifact, protocol, or policy mismatch fails baseline binding."""
    base = _make_baseline()
    fb_kwargs: dict[str, object] = {
        "evaluation_id": base.validation_evaluation_id,
        "experiment_id": "exp_dummy_00",
        "artifact_id": "art_base_01",
        "artifact_sha256": SYNTHETIC_SHA_1,
        "provenance_sha256": SYNTHETIC_SHA_2,
        "execution_status": "COMPLETED",
        "verdict": "PASS",
        "eligible_for_champion_selection": False,
        "include_metrics": True,
    }
    fb_kwargs.update(fb_override)
    fb = _make_private_feedback(**fb_kwargs)  # type: ignore[arg-type]
    with pytest.raises(FrozenCandidateValidationError):
        validate_baseline_validation_binding(base, fb)


def test_category_h_baseline_binding_rejects_corruption_and_non_model_inputs() -> None:
    """Corrupted nested metrics envelope / records fail; structural binding does not verify baseline usability."""
    base = _make_baseline()
    fb = _make_private_feedback(
        evaluation_id=base.validation_evaluation_id,
        experiment_id="exp_dummy_00",
        artifact_id="art_base_01",
        artifact_sha256=SYNTHETIC_SHA_1,
        provenance_sha256=SYNTHETIC_SHA_2,
        execution_status="COMPLETED",
        verdict="FAIL",
        eligible_for_champion_selection=False,
        include_metrics=True,
    )
    # FAIL with metrics binds structurally even though runtime baseline usability policy is deferred
    assert validate_baseline_validation_binding(base, fb) is None

    bad_env = fb.metrics_envelope.model_copy(update={"evaluation_id": "eval_wrong"})  # type: ignore[union-attr]
    bad_fb = fb.model_copy(update={"metrics_envelope": bad_env})
    with pytest.raises(ValidationError):
        validate_baseline_validation_binding(base, bad_fb)

    secret_marker = "secret-base-bind-leak"
    with pytest.raises(FrozenCandidateValidationError) as exc1:
        validate_baseline_validation_binding({"bad": secret_marker}, fb)  # type: ignore[arg-type]
    assert secret_marker not in str(exc1.value)

    with pytest.raises(FrozenCandidateValidationError) as exc2:
        validate_baseline_validation_binding(base, {"bad": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc2.value)


# ---------------------------------------------------------------------------
# Category I — Released feedback correspondence
# ---------------------------------------------------------------------------


def test_category_i_valid_champion_released_feedback_binding_general_and_initial() -> None:
    """General and initial FrozenChampion bind cleanly to eligible COMPLETED PASS ReleasedValidationFeedback."""
    champ = _make_champion(attempt=4, decision_threshold=0.7)
    released = _make_released_feedback(attempt=4)
    assert validate_champion_released_feedback_binding(champ, released) is None

    init_champ = _make_champion(attempt=2, decision_threshold=0.5, initial=True)
    init_rel = _make_released_feedback(attempt=2, initial=True)
    assert validate_initial_campaign_champion_released_feedback_binding(init_champ, init_rel) is None


@pytest.mark.parametrize(
    "rel_override",
    [
        {"campaign_id": "camp_other"},
        {"run_id": "run_other"},
        {"experiment_id": "exp_other"},
        {"attempt": 2},
        {"artifact_id": "art_other"},
        {"artifact_sha256": SYNTHETIC_SHA_9},
        {"provenance_sha256": SYNTHETIC_SHA_8},
        {"split_manifest_id": SYNTHETIC_SHA_7},
        {"evaluation_id": "eval_other"},
        {"evaluation_protocol_version": "val_proto_v99"},
        {"judge_policy_version": "policy_v99"},
        {"eligible_for_champion_selection": False},
        {"verdict": "FAIL", "eligible_for_champion_selection": False},
        {"execution_status": "REJECTED", "verdict": "FAIL", "eligible_for_champion_selection": False},
        {"execution_status": "FAILED", "verdict": "INCONCLUSIVE", "eligible_for_champion_selection": False},
    ],
)
def test_category_i_released_feedback_binding_rejects_mismatches_and_non_eligible(
    rel_override: dict[str, object],
) -> None:
    """Released correspondence rejects any identity/protocol/policy mismatch or non-eligible/non-PASS projection."""
    champ = _make_champion()
    released = _make_released_feedback(**rel_override)  # type: ignore[arg-type]
    with pytest.raises(FrozenCandidateValidationError):
        validate_champion_released_feedback_binding(champ, released)


def test_category_i_released_feedback_binding_rejects_corruption_and_non_model_inputs() -> None:
    """Corrupted general/initial released projections fail closed and wrong types raise non-leaking errors."""
    champ = _make_champion()
    released = _make_released_feedback()

    bad_scope_rel = released.model_copy(update={"evaluation_scope": "FINAL"})
    with pytest.raises(ValidationError):
        validate_champion_released_feedback_binding(champ, bad_scope_rel)

    init_bad_ident = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="camp_synth_01",
        run_id="run_synth_01",
        experiment_id="exp_champ_01",
        attempt=3,
    )
    init_bad_ref = InitialCampaignArtifactReference.model_construct(
        identity=init_bad_ident,
        artifact_id="art_champ_01",
        artifact_uri="camp_synth_01/exp_champ_01/attempt_003/pipeline.joblib",
        artifact_sha256=SYNTHETIC_SHA_A,
        provenance_sha256=SYNTHETIC_SHA_B,
        split_manifest_id=SYNTHETIC_SHA_C,
    )
    init_bad_rel = InitialCampaignReleasedValidationFeedback.model_construct(
        schema_version=SCHEMA_VERSION,
        evaluation_id="eval_champ_01",
        candidate_reference=init_bad_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="val_proto_v1",
        judge_policy_version="policy_v1",
        execution_status="COMPLETED",
        verdict="PASS",
        eligible_for_champion_selection=True,
        audit_reference="audit_synth_01",
    )
    with pytest.raises(ValidationError):
        validate_champion_released_feedback_binding(champ, init_bad_rel)

    secret_marker = "secret-rel-bind-leak"
    with pytest.raises(FrozenCandidateValidationError) as exc1:
        validate_champion_released_feedback_binding({"bad": secret_marker}, released)  # type: ignore[arg-type]
    assert secret_marker not in str(exc1.value)

    with pytest.raises(FrozenCandidateValidationError) as exc2:
        validate_champion_released_feedback_binding(champ, {"bad": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc2.value)


# ---------------------------------------------------------------------------
# Category J — Champion and baseline pair consistency
# ---------------------------------------------------------------------------


def test_category_j_valid_pair_allows_different_runs_timestamps_and_equal_provenance_sha() -> None:
    """Valid champion/baseline pairs allow different run_id, different frozen_at_utc, and equal provenance_sha256."""
    champ = _make_champion(
        run_id="run_champ_99",
        attempt=3,
        decision_threshold=0.45,
        provenance_sha256=SYNTHETIC_SHA_8,
        frozen_at_utc="2026-12-16T14:00:00Z",
    )
    base = _make_baseline(
        run_id="run_base_01",
        attempt=4,
        decision_threshold=0.45,
        provenance_sha256=SYNTHETIC_SHA_8,
        frozen_at_utc="2026-12-16T10:00:00Z",
    )
    assert validate_frozen_candidate_pair(champ, base) is None

    init_champ = _make_champion(
        run_id="run_champ_02",
        attempt=1,
        decision_threshold=0.5,
        frozen_at_utc="2026-12-16T12:10:00Z",
        initial=True,
    )
    init_base = _make_baseline(
        run_id="run_base_01",
        attempt=2,
        decision_threshold=0.5,
        frozen_at_utc="2026-12-16T11:10:00Z",
        initial=True,
    )
    assert validate_initial_campaign_frozen_candidate_pair(init_champ, init_base) is None


@pytest.mark.parametrize(
    "base_override",
    [
        {"campaign_id": "camp_other"},
        {"dataset_fingerprint": SYNTHETIC_SHA_9},
        {"split_manifest_id": SYNTHETIC_SHA_9},
        {"training_protocol_version": "train_proto_v99"},
        {"development_protocol_version": "dev_proto_v99"},
        {"validation_protocol_version": "val_proto_v99"},
        {"judge_policy_version": "policy_v99"},
        {"decision_threshold": 0.65},
    ],
)
def test_category_j_pair_rejects_shared_field_mismatches(
    base_override: dict[str, object],
) -> None:
    """Champion and baseline must agree on campaign, dataset/split, all protocols, policy, and threshold."""
    champ = _make_champion()
    base = _make_baseline(**base_override)  # type: ignore[arg-type]
    with pytest.raises(FrozenCandidateValidationError):
        validate_frozen_candidate_pair(champ, base)


def test_category_j_pair_rejects_distinctness_violations() -> None:
    """Pair validation enforces distinct logical/execution identity, artifact id/uri/sha, eval id, and freeze id."""
    champ = _make_champion()

    # 1. Same logical experiment (different attempt avoids identical execution_key and canonical artifact_uri)
    same_logical = _make_baseline(experiment_id=champ.candidate_reference.identity.experiment_id, attempt=2)
    with pytest.raises(FrozenCandidateValidationError):
        validate_frozen_candidate_pair(champ, same_logical)

    # 2. Same execution identity (canonical artifact_uri overlaps with same (campaign_id, experiment_id, attempt))
    same_exec = _make_baseline(
        experiment_id=champ.candidate_reference.identity.experiment_id,
        attempt=champ.candidate_reference.identity.attempt,
    )
    with pytest.raises(FrozenCandidateValidationError):
        validate_frozen_candidate_pair(champ, same_exec)

    # 3. Same artifact_id
    with pytest.raises(FrozenCandidateValidationError):
        validate_frozen_candidate_pair(
            champ,
            _make_baseline(artifact_id=champ.candidate_reference.artifact_id),
        )

    # 4. Same artifact_sha256
    with pytest.raises(FrozenCandidateValidationError):
        validate_frozen_candidate_pair(
            champ,
            _make_baseline(artifact_sha256=champ.candidate_reference.artifact_sha256),
        )

    # 5. Same validation_evaluation_id
    with pytest.raises(FrozenCandidateValidationError):
        validate_frozen_candidate_pair(
            champ,
            _make_baseline(validation_evaluation_id=champ.validation_evaluation_id),
        )

    # 6. Same freeze_id / baseline_freeze_id
    with pytest.raises(FrozenCandidateValidationError):
        validate_frozen_candidate_pair(
            champ,
            _make_baseline(baseline_freeze_id=champ.freeze_id),
        )

    # 7. Isolated artifact_uri collision via model_copy (bypasses URI-to-identity equality if unvalidated)
    base_valid = _make_baseline()
    dup_uri_ref = base_valid.candidate_reference.model_copy(
        update={"artifact_uri": champ.candidate_reference.artifact_uri}
    )
    dup_uri_base = base_valid.model_copy(update={"candidate_reference": dup_uri_ref})
    with pytest.raises(ValidationError):
        validate_frozen_candidate_pair(champ, dup_uri_base)


def test_category_j_pair_rejects_corrupted_models_and_non_model_inputs() -> None:
    """Corrupted schema_version, corrupted initial pair, and wrong types fail closed cleanly."""
    champ = _make_champion()
    base = _make_baseline()

    bad_schema_base = base.model_copy(update={"schema_version": "2.0.0"})
    with pytest.raises(ValidationError):
        validate_frozen_candidate_pair(champ, bad_schema_base)

    init_champ = _make_champion(initial=True)
    gen_base_bad_attempt = _make_baseline(attempt=3, initial=False)
    with pytest.raises(ValidationError):
        validate_initial_campaign_frozen_candidate_pair(init_champ, gen_base_bad_attempt)

    secret_marker = "secret-pair-leak"
    with pytest.raises(FrozenCandidateValidationError) as exc1:
        validate_frozen_candidate_pair({"bad": secret_marker}, base)  # type: ignore[arg-type]
    assert secret_marker not in str(exc1.value)

    with pytest.raises(FrozenCandidateValidationError) as exc2:
        validate_frozen_candidate_pair(champ, {"bad": secret_marker})  # type: ignore[arg-type]
    assert secret_marker not in str(exc2.value)


# ---------------------------------------------------------------------------
# Category K — Adversarial serialization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model_cls", "builder", "allowed_keys"),
    [
        (FrozenChampion, lambda: _make_champion(initial=False), CHAMPION_ALLOWED_FIELDS),
        (InitialCampaignFrozenChampion, lambda: _make_champion(initial=True), CHAMPION_ALLOWED_FIELDS),
        (FrozenBaseline, lambda: _make_baseline(initial=False), BASELINE_ALLOWED_FIELDS),
        (InitialCampaignFrozenBaseline, lambda: _make_baseline(initial=True), BASELINE_ALLOWED_FIELDS),
    ],
)
def test_category_k_adversarial_json_nested_keys_types_and_allowlist(
    model_cls: type[FrozenChampion | FrozenBaseline],
    builder: object,
    allowed_keys: frozenset[str],
) -> None:
    """Serialized freeze records match strict allowlist and reject nested unknowns, bad types, URIs, and digests."""
    instance = builder()  # type: ignore[operator]
    raw_json = instance.model_dump_json()
    base_data = json.loads(raw_json)
    assert set(base_data.keys()) == allowed_keys

    # Unknown top-level key
    d_root = json.loads(raw_json)
    d_root["unexpected_root"] = "bad"
    with pytest.raises(ValidationError):
        model_cls.model_validate_json(json.dumps(d_root))

    # Unknown nested candidate_reference key
    d_ref = json.loads(raw_json)
    d_ref["candidate_reference"]["unexpected_ref"] = "bad"
    with pytest.raises(ValidationError):
        model_cls.model_validate_json(json.dumps(d_ref))

    # Unknown nested identity key
    d_ident = json.loads(raw_json)
    d_ident["candidate_reference"]["identity"]["unexpected_ident"] = "bad"
    with pytest.raises(ValidationError):
        model_cls.model_validate_json(json.dumps(d_ident))

    # Invalid nested types, URI, digest, timestamp, threshold
    mutators = [
        lambda d: d["candidate_reference"]["identity"].__setitem__("attempt", "1"),
        lambda d: d["candidate_reference"]["identity"].__setitem__("attempt", True),
        lambda d: d.__setitem__("decision_threshold", "0.5"),
        lambda d: d.__setitem__("decision_threshold", True),
        lambda d: d["candidate_reference"].__setitem__(
            "artifact_uri", "../camp_synth_01/exp_champ_01/attempt_001/pipeline.joblib"
        ),
        lambda d: d.__setitem__("dataset_fingerprint", "D" * 64),
        lambda d: d.__setitem__("frozen_at_utc", "2026-12-16T12:00:00"),
    ]
    for mutate in mutators:
        d_mut = json.loads(raw_json)
        mutate(d_mut)
        with pytest.raises(ValidationError):
            model_cls.model_validate_json(json.dumps(d_mut))


@pytest.mark.parametrize(
    ("extra_field", "extra_value"),
    [
        ("final_metrics", {"auroc": 0.99}),
        ("final_predictions", [0.1, 0.9]),
        ("final_probabilities", [0.1, 0.9]),
        ("final_labels", [0, 1]),
        ("final_dataset_path", "data/final.parquet"),
        ("evaluation_dataset_identity", SYNTHETIC_SHA_E),
        ("patient_ids", ["p1"]),
        ("raw_patient_data", [{"age": 60}]),
        ("predictions", [0.5]),
        ("probabilities", [0.5]),
        ("metrics_envelope", {}),
        ("gate_results", []),
        ("private_feedback", {}),
        ("released_feedback", {}),
        ("model_object", "pickle"),
        ("model_bytes", "bytes"),
        ("artifact_path", "/tmp/pipeline.joblib"),
        ("absolute_path", "C:\\models\\pipeline.joblib"),
        ("raw_exception", "RuntimeError"),
        ("traceback", "Traceback"),
        ("optimization_closed", True),
        ("freeze_authorized", True),
        ("final_authorized", True),
        ("allow_final_test", True),
        ("ignore_budget", True),
        ("override_policy", True),
        ("force_freeze", True),
        ("authorization_token", "tok"),
        ("credentials", {"secret": "s"}),
    ],
)
@pytest.mark.parametrize(
    ("model_cls", "builder"),
    [
        (FrozenChampion, lambda: _make_champion(initial=False)),
        (InitialCampaignFrozenChampion, lambda: _make_champion(initial=True)),
        (FrozenBaseline, lambda: _make_baseline(initial=False)),
        (InitialCampaignFrozenBaseline, lambda: _make_baseline(initial=True)),
    ],
)
def test_category_k_rejects_prohibited_field_injection(
    model_cls: type[FrozenChampion | FrozenBaseline],
    builder: object,
    extra_field: str,
    extra_value: object,
) -> None:
    """All general and initial freeze contracts reject private evidence, final holdout data, and authority flags."""
    data = json.loads(builder().model_dump_json())  # type: ignore[operator]
    data[extra_field] = extra_value
    with pytest.raises(ValidationError):
        model_cls.model_validate_json(json.dumps(data))


# ---------------------------------------------------------------------------
# Category L — Governance characterization
# ---------------------------------------------------------------------------


def test_category_l_freeze_contracts_do_not_verify_closure_ranking_roles_or_usability() -> None:
    """Structural freeze records and bindings do not prove closure, pool completeness, ranking, model role, dummy exclusion, or baseline usability."""
    champ = _make_champion(
        selection_policy_version="unverified_sel_policy_v1",
        frozen_at_utc="2099-01-01T00:00:00Z",
    )
    base = _make_baseline(frozen_at_utc="2099-01-02T00:00:00Z")
    fb_base_inconclusive = _make_private_feedback(
        evaluation_id=base.validation_evaluation_id,
        experiment_id="exp_dummy_00",
        artifact_id="art_base_01",
        artifact_sha256=SYNTHETIC_SHA_1,
        provenance_sha256=SYNTHETIC_SHA_2,
        execution_status="COMPLETED",
        verdict="INCONCLUSIVE",
        eligible_for_champion_selection=False,
        include_metrics=True,
    )

    assert validate_frozen_candidate_pair(champ, base) is None
    assert validate_baseline_validation_binding(base, fb_base_inconclusive) is None


def test_category_l_freeze_contracts_do_not_verify_bytes_thresholds_time_or_persistence() -> None:
    """Valid SHA-256 digests, thresholds, and UTC strings do not verify files, training thresholds, or persistent freezes."""
    champ_a = _make_champion(freeze_id="freeze_a", frozen_at_utc="2020-01-01T00:00:00Z")
    champ_b = _make_champion(freeze_id="freeze_b", frozen_at_utc="2099-12-31T23:59:59Z")

    assert validate_frozen_champion(champ_a) == champ_a
    assert validate_frozen_champion(champ_b) == champ_b
    assert not hasattr(champ_a, "persisted")


def test_category_l_freeze_contracts_do_not_authorize_release_or_final_holdout_access() -> None:
    """Freeze records and released feedback bindings never grant final holdout authorization or release."""
    champ = _make_champion()
    released = _make_released_feedback()

    assert validate_champion_released_feedback_binding(champ, released) is None
    assert not hasattr(champ, "final_authorized")
    assert not hasattr(champ, "allow_final_test")
    assert not hasattr(champ, "release_authorized")
