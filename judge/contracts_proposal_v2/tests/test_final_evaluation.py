"""Executable regression tests for Step 2.5.8 independent final evaluation contracts."""

import ast
import copy
import json
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from contracts.artifact import (
    CandidateArtifactReference,
    InitialCampaignArtifactReference,
    canonical_artifact_uri,
)
from contracts.common import StrictContract
from contracts.final_evaluation import (
    FINAL_GATE_FEEDBACK_COMPATIBILITY,
    FinalCampaignTerminalStatus,
    FinalEvaluationContractValidationError,
    FinalEvaluationRequest,
    FinalEvaluationScope,
    FinalFeedbackCode,
    FinalGateFeedbackCode,
    FinalGateId,
    FinalGateResult,
    InitialCampaignFinalEvaluationRequest,
    InitialCampaignPrivateFinalEvaluationRecord,
    PrivateFinalEvaluationRecord,
    PublicFinalEvaluationResult,
    PublicFinalFeedbackCode,
    validate_final_evaluation_request,
    validate_final_gate_result,
    validate_final_request_private_record_binding,
    validate_initial_campaign_final_evaluation_request,
    validate_initial_campaign_final_request_private_record_binding,
    validate_initial_campaign_private_final_evaluation_record,
    validate_initial_campaign_private_public_final_result_binding,
    validate_private_final_evaluation_record,
    validate_private_public_final_result_binding,
    validate_public_final_evaluation_result,
)
from contracts.frozen_candidates import (
    FrozenBaseline,
    FrozenChampion,
    InitialCampaignFrozenBaseline,
    InitialCampaignFrozenChampion,
)
from contracts.gate_result import (
    GateContextEntry,
    GateFeedbackCode,
    GateResult,
)
from contracts.identity import (
    CandidateExecutionIdentity,
    InitialCampaignExecutionIdentity,
)
from contracts.judge_feedback import (
    JudgeFeedback,
    validate_judge_feedback,
)
from contracts.judge_gateway import (
    JudgeEvaluationAcknowledgement,
    JudgeFeedbackRetrievalRequest,
    JudgeFeedbackRetrievalResult,
    ReleasedValidationFeedback,
    validate_released_validation_feedback,
)
from contracts.judge_request import JudgeRequest
from contracts.metrics_envelope import JudgeMetricsEnvelope


_DATASET_FP = "a" * 64
_CHAMP_ART_SHA = "b" * 64
_CHAMP_PROV_SHA = "c" * 64
_BASE_ART_SHA = "d" * 64
_BASE_PROV_SHA = "e" * 64
_SPLIT_SHA = "f" * 64
_FINAL_DATASET_SHA = "1" * 64
_CHAMP_METRICS_SHA = "2" * 64
_BASE_METRICS_SHA = "3" * 64

_PROTOCOL_TRAIN = "train_proto_v1"
_PROTOCOL_DEV = "dev_proto_v1"
_PROTOCOL_VAL = "val_proto_v1"
_PROTOCOL_FINAL = "final_proto_v1"
_JUDGE_POLICY = "judge_policy_v1"
_SELECTION_POLICY = "selection_policy_v1"
_FROZEN_UTC_CHAMP = "2026-12-16T10:00:00Z"
_FROZEN_UTC_BASE = "2026-12-16T10:05:00Z"

_VALID_DECISION_COMBINATIONS: tuple[tuple[str, str, str], ...] = (
    ("COMPLETED", "PASS", "FINAL_APPROVED"),
    ("COMPLETED", "FAIL", "FINAL_REJECTED"),
    ("COMPLETED", "INCONCLUSIVE", "FINAL_INCONCLUSIVE"),
    ("REJECTED", "FAIL", "FINAL_REJECTED"),
    ("REJECTED", "INCONCLUSIVE", "FINAL_INCONCLUSIVE"),
    ("FAILED", "INCONCLUSIVE", "FINAL_FAILED_OR_UNKNOWN"),
)

_ALL_DECISION_COMBINATIONS: tuple[tuple[str, str, str], ...] = tuple(
    (exec_status, verdict, terminal_status)
    for exec_status in ("COMPLETED", "REJECTED", "FAILED")
    for verdict in ("PASS", "FAIL", "INCONCLUSIVE")
    for terminal_status in get_args(FinalCampaignTerminalStatus)
)

_ALL_GATE_COMPATIBILITY_PAIRS: tuple[tuple[str, str, bool], ...] = tuple(
    (
        gate_id,
        feedback_code,
        feedback_code in FINAL_GATE_FEEDBACK_COMPATIBILITY[gate_id],
    )
    for gate_id in get_args(FinalGateId)
    for feedback_code in get_args(FinalGateFeedbackCode)
)

_PROHIBITED_PUBLIC_FIELDS: tuple[tuple[str, Any], ...] = (
    ("final_dataset_identity", _FINAL_DATASET_SHA),
    ("final_dataset_path", "data/final.parquet"),
    ("final_metrics", {"auroc": 0.91}),
    ("champion_metrics", {"auroc": 0.91}),
    ("baseline_metrics", {"auroc": 0.50}),
    ("champion_metrics_report_sha256", _CHAMP_METRICS_SHA),
    ("baseline_metrics_report_sha256", _BASE_METRICS_SHA),
    ("metrics_envelope", {"metrics_report_sha256": _CHAMP_METRICS_SHA}),
    ("metrics_report", {"auroc": 0.91}),
    ("gate_results", ()),
    ("private_feedback", {"verdict": "PASS"}),
    ("private_record", {"final_evaluation_id": "final_eval_01"}),
    ("frozen_champion", {"freeze_id": "freeze_champ_01"}),
    ("frozen_baseline", {"baseline_freeze_id": "freeze_base_01"}),
    ("baseline_freeze_id", "freeze_base_01"),
    ("baseline_artifact_id", "art_base_01"),
    ("baseline_artifact_sha256", _BASE_ART_SHA),
    ("predictions", [0, 1]),
    ("probabilities", [0.2, 0.8]),
    ("labels", [0, 1]),
    ("patient_ids", ["p_001"]),
    ("landmark_ids", ["lm_001"]),
    ("raw_patient_data", {"age": 61}),
    ("per_sample_predictions", [{"prob": 0.8}]),
    ("confusion_matrix", [[10, 2], [1, 12]]),
    ("calibration_summary", {"ece": 0.02}),
    ("subgroup_metrics", {"sex_f": 0.9}),
    ("auroc", 0.91),
    ("average_precision", 0.85),
    ("recall", 0.80),
    ("specificity", 0.88),
    ("brier_score", 0.11),
    ("decision_threshold", 0.5),
    ("authorization_id", "auth_final_01"),
    ("authorization_token", "secret-token"),
    ("credentials", {"api_key": "secret"}),
    ("mlflow_run_id", "mlflow_run_01"),
    ("duration_seconds", 4.25),
    ("raw_exception", "RuntimeError: trace"),
    ("traceback", "Traceback (most recent call last):"),
    ("artifact_uri", "camp_alpha/exp_champ/attempt_001/pipeline.joblib"),
    ("artifact_path", "/restricted/models/pipeline.joblib"),
    ("provenance_sha256", _CHAMP_PROV_SHA),
    ("allow_final_test", True),
    ("retry_allowed", True),
    ("retry_final", True),
    ("override_policy", True),
    ("ignore_budget", True),
    ("resume_optimization", True),
)


class _RequestWrapper(StrictContract):
    request: FinalEvaluationRequest


class _PrivateRecordWrapper(StrictContract):
    record: PrivateFinalEvaluationRecord


def _make_champion(
    *,
    attempt: int = 1,
    decision_threshold: float = 0.5,
    initial: bool = False,
    campaign_id: str = "camp_alpha",
    run_id: str = "run_champ_01",
    experiment_id: str = "exp_champ",
    freeze_id: str = "freeze_champ_01",
    artifact_id: str = "art_champ_01",
    artifact_sha256: str = _CHAMP_ART_SHA,
    provenance_sha256: str = _CHAMP_PROV_SHA,
    split_manifest_id: str = _SPLIT_SHA,
    dataset_fingerprint: str = _DATASET_FP,
    validation_evaluation_id: str = "val_eval_champ_01",
    judge_policy_version: str = _JUDGE_POLICY,
    selection_policy_version: str = _SELECTION_POLICY,
    frozen_at_utc: str = _FROZEN_UTC_CHAMP,
) -> FrozenChampion:
    ident_cls = (
        InitialCampaignExecutionIdentity if initial else CandidateExecutionIdentity
    )
    ref_cls = (
        InitialCampaignArtifactReference if initial else CandidateArtifactReference
    )
    champ_cls = InitialCampaignFrozenChampion if initial else FrozenChampion
    identity = ident_cls(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
    )
    ref = ref_cls(
        identity=identity,
        artifact_id=artifact_id,
        artifact_uri=canonical_artifact_uri(identity),
        artifact_sha256=artifact_sha256,
        provenance_sha256=provenance_sha256,
        split_manifest_id=split_manifest_id,
    )
    return champ_cls(
        freeze_id=freeze_id,
        candidate_reference=ref,
        dataset_fingerprint=dataset_fingerprint,
        training_protocol_version=_PROTOCOL_TRAIN,
        development_protocol_version=_PROTOCOL_DEV,
        validation_protocol_version=_PROTOCOL_VAL,
        validation_evaluation_id=validation_evaluation_id,
        judge_policy_version=judge_policy_version,
        selection_policy_version=selection_policy_version,
        decision_threshold=decision_threshold,
        frozen_at_utc=frozen_at_utc,
    )


def _make_baseline(
    *,
    attempt: int = 1,
    decision_threshold: float = 0.5,
    initial: bool = False,
    campaign_id: str = "camp_alpha",
    run_id: str = "run_base_01",
    experiment_id: str = "exp_dummy_base",
    baseline_freeze_id: str = "freeze_base_01",
    artifact_id: str = "art_base_01",
    artifact_sha256: str = _BASE_ART_SHA,
    provenance_sha256: str = _BASE_PROV_SHA,
    split_manifest_id: str = _SPLIT_SHA,
    dataset_fingerprint: str = _DATASET_FP,
    validation_evaluation_id: str = "val_eval_base_01",
    judge_policy_version: str = _JUDGE_POLICY,
    frozen_at_utc: str = _FROZEN_UTC_BASE,
) -> FrozenBaseline:
    ident_cls = (
        InitialCampaignExecutionIdentity if initial else CandidateExecutionIdentity
    )
    ref_cls = (
        InitialCampaignArtifactReference if initial else CandidateArtifactReference
    )
    base_cls = InitialCampaignFrozenBaseline if initial else FrozenBaseline
    identity = ident_cls(
        campaign_id=campaign_id,
        run_id=run_id,
        experiment_id=experiment_id,
        attempt=attempt,
    )
    ref = ref_cls(
        identity=identity,
        artifact_id=artifact_id,
        artifact_uri=canonical_artifact_uri(identity),
        artifact_sha256=artifact_sha256,
        provenance_sha256=provenance_sha256,
        split_manifest_id=split_manifest_id,
    )
    return base_cls(
        baseline_freeze_id=baseline_freeze_id,
        candidate_reference=ref,
        dataset_fingerprint=dataset_fingerprint,
        training_protocol_version=_PROTOCOL_TRAIN,
        development_protocol_version=_PROTOCOL_DEV,
        validation_protocol_version=_PROTOCOL_VAL,
        validation_evaluation_id=validation_evaluation_id,
        judge_policy_version=judge_policy_version,
        decision_threshold=decision_threshold,
        frozen_at_utc=frozen_at_utc,
    )


def _make_gate(
    gate_id: str = "G07_DATASET",
    outcome: str = "PASS",
    blocking: bool = True,
    feedback_code: str | None = None,
    safe_context: tuple[GateContextEntry, ...] = (
        GateContextEntry(key="evidence_status", value="VERIFIED"),
    ),
    evidence_reference: str | None = "ev_final_01",
) -> FinalGateResult:
    return FinalGateResult(
        gate_id=gate_id,
        outcome=outcome,
        blocking=blocking,
        feedback_code=feedback_code,
        safe_context=safe_context,
        evidence_reference=evidence_reference,
    )


def _make_final_request(
    *,
    initial: bool = False,
    with_baseline: bool = True,
    champion: FrozenChampion | None = None,
    baseline: FrozenBaseline | None = None,
    final_evaluation_id: str = "final_eval_01",
    final_evaluation_protocol_version: str = _PROTOCOL_FINAL,
    judge_policy_version: str = _JUDGE_POLICY,
    authorization_id: str = "auth_final_01",
) -> FinalEvaluationRequest:
    champ = champion or _make_champion(initial=initial)
    if with_baseline:
        base = baseline or _make_baseline(initial=initial)
    else:
        base = None
    cls = (
        InitialCampaignFinalEvaluationRequest if initial else FinalEvaluationRequest
    )
    return cls(
        final_evaluation_id=final_evaluation_id,
        frozen_champion=champ,
        frozen_baseline=base,
        evaluation_scope="FINAL",
        final_evaluation_protocol_version=final_evaluation_protocol_version,
        judge_policy_version=judge_policy_version,
        authorization_id=authorization_id,
    )


def _make_private_record(
    *,
    initial: bool = False,
    with_baseline: bool = True,
    champion: FrozenChampion | None = None,
    baseline: FrozenBaseline | None = None,
    final_evaluation_id: str = "final_eval_01",
    final_evaluation_protocol_version: str = _PROTOCOL_FINAL,
    judge_policy_version: str = _JUDGE_POLICY,
    execution_status: str = "COMPLETED",
    verdict: str = "PASS",
    campaign_terminal_status: str = "FINAL_APPROVED",
    final_dataset_identity: str | None = _FINAL_DATASET_SHA,
    champion_metrics_report_sha256: str | None = _CHAMP_METRICS_SHA,
    baseline_metrics_report_sha256: str | None = _BASE_METRICS_SHA,
    gate_results: tuple[FinalGateResult, ...] | None = None,
    feedback_codes: tuple[str, ...] | None = None,
    audit_reference: str = "audit_final_01",
    mlflow_run_id: str | None = "mlflow_final_01",
    duration_seconds: float | None = 3.5,
) -> PrivateFinalEvaluationRecord:
    champ = champion or _make_champion(initial=initial)
    base = (baseline or _make_baseline(initial=initial)) if with_baseline else None
    if gate_results is None:
        if verdict == "PASS":
            gate_results = (
                _make_gate(gate_id="G07_DATASET", outcome="PASS", blocking=True),
                _make_gate(gate_id="F04_PERFORMANCE", outcome="PASS", blocking=True),
            )
        elif verdict == "FAIL":
            gate_results = (
                _make_gate(gate_id="G07_DATASET", outcome="PASS", blocking=True),
                _make_gate(
                    gate_id="G03_ARTIFACT",
                    outcome="FAIL",
                    blocking=True,
                    feedback_code="ARTIFACT_INTEGRITY_FAILED",
                ),
            )
        else:
            gate_results = (
                _make_gate(
                    gate_id="G12_LEAKAGE",
                    outcome="INCONCLUSIVE",
                    blocking=True,
                    feedback_code="LEAKAGE_EVIDENCE_INCOMPLETE",
                ),
            )
    if feedback_codes is None:
        gate_codes = tuple(
            dict.fromkeys(
                g.feedback_code for g in gate_results if g.feedback_code is not None
            )
        )
        feedback_codes = (*gate_codes, campaign_terminal_status)

    cls = (
        InitialCampaignPrivateFinalEvaluationRecord
        if initial
        else PrivateFinalEvaluationRecord
    )
    return cls(
        final_evaluation_id=final_evaluation_id,
        frozen_champion=champ,
        frozen_baseline=base,
        evaluation_scope="FINAL",
        final_evaluation_protocol_version=final_evaluation_protocol_version,
        judge_policy_version=judge_policy_version,
        execution_status=execution_status,
        verdict=verdict,
        campaign_terminal_status=campaign_terminal_status,
        final_dataset_identity=final_dataset_identity,
        champion_metrics_report_sha256=champion_metrics_report_sha256,
        baseline_metrics_report_sha256=(
            baseline_metrics_report_sha256 if with_baseline else None
        ),
        gate_results=gate_results,
        feedback_codes=feedback_codes,
        audit_reference=audit_reference,
        mlflow_run_id=mlflow_run_id,
        duration_seconds=duration_seconds,
    )


def _make_public_result(
    *,
    campaign_id: str = "camp_alpha",
    freeze_id: str = "freeze_champ_01",
    final_evaluation_id: str = "final_eval_01",
    artifact_id: str = "art_champ_01",
    artifact_sha256: str = _CHAMP_ART_SHA,
    final_evaluation_protocol_version: str = _PROTOCOL_FINAL,
    execution_status: str = "COMPLETED",
    verdict: str = "PASS",
    campaign_terminal_status: str = "FINAL_APPROVED",
    feedback_codes: tuple[str, ...] | None = None,
    audit_reference: str = "audit_final_01",
) -> PublicFinalEvaluationResult:
    return PublicFinalEvaluationResult(
        campaign_id=campaign_id,
        freeze_id=freeze_id,
        final_evaluation_id=final_evaluation_id,
        artifact_id=artifact_id,
        artifact_sha256=artifact_sha256,
        final_evaluation_protocol_version=final_evaluation_protocol_version,
        execution_status=execution_status,
        verdict=verdict,
        campaign_terminal_status=campaign_terminal_status,
        feedback_codes=(
            feedback_codes
            if feedback_codes is not None
            else (campaign_terminal_status,)
        ),
        audit_reference=audit_reference,
    )


# ---------------------------------------------------------------------------
# Category A — Valid general final requests
# ---------------------------------------------------------------------------


def test_category_a_valid_general_final_requests_roundtrip_and_immutability() -> None:
    req_with_base = _make_final_request(initial=False, with_baseline=True)
    req_no_base = _make_final_request(
        initial=False,
        with_baseline=False,
        champion=_make_champion(attempt=5, decision_threshold=0.75, initial=False),
    )

    assert set(FinalEvaluationRequest.model_fields.keys()) == {
        "schema_version",
        "final_evaluation_id",
        "frozen_champion",
        "frozen_baseline",
        "evaluation_scope",
        "final_evaluation_protocol_version",
        "judge_policy_version",
        "authorization_id",
    }
    assert req_with_base.frozen_baseline is not None
    assert req_no_base.frozen_baseline is None
    assert req_no_base.frozen_champion.candidate_reference.identity.attempt == 5
    assert req_no_base.frozen_champion.decision_threshold == 0.75

    for req in (req_with_base, req_no_base):
        py_roundtrip = FinalEvaluationRequest.model_validate(req.model_dump())
        json_roundtrip = FinalEvaluationRequest.model_validate_json(
            req.model_dump_json()
        )
        assert py_roundtrip == req
        assert json_roundtrip == req
        assert validate_final_evaluation_request(req) == req
        with pytest.raises(ValidationError):
            req.final_evaluation_id = "mutated_id"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Category B — Invalid final requests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_field",
    [
        "final_evaluation_id",
        "frozen_champion",
        "evaluation_scope",
        "final_evaluation_protocol_version",
        "judge_policy_version",
        "authorization_id",
    ],
)
def test_category_b_request_rejects_missing_required_fields(
    missing_field: str,
) -> None:
    payload = _make_final_request(with_baseline=True).model_dump()
    payload.pop(missing_field)
    with pytest.raises(ValidationError):
        FinalEvaluationRequest.model_validate(payload)


def test_category_b_request_rejects_invalid_scope_versions_ids_and_policy_alignment() -> None:
    base_payload = _make_final_request(with_baseline=True).model_dump()

    for key, bad_val in (
        ("schema_version", "2.0.0"),
        ("schema_version", "v1.0.0"),
        ("final_evaluation_id", "con"),
        ("final_evaluation_id", "BAD_UPPER"),
        ("final_evaluation_protocol_version", "-bad"),
        ("judge_policy_version", "nul"),
        ("authorization_id", "bad id"),
        ("evaluation_scope", "VALIDATION"),
        ("evaluation_scope", "FINAL_APPROVED"),
    ):
        mutated = copy.deepcopy(base_payload)
        mutated[key] = bad_val
        with pytest.raises(ValidationError):
            FinalEvaluationRequest.model_validate(mutated)

    # Top-level judge_policy_version mismatch with frozen_champion or frozen_baseline.
    req_valid = _make_final_request(with_baseline=True)
    with pytest.raises(ValidationError):
        validate_final_evaluation_request(
            req_valid.model_copy(
                update={"judge_policy_version": "other_policy_v2"}
            )
        )
    with pytest.raises(ValidationError):
        FinalEvaluationRequest(
            final_evaluation_id="final_eval_01",
            frozen_champion=_make_champion(judge_policy_version="other_policy_v2"),
            frozen_baseline=_make_baseline(judge_policy_version=_JUDGE_POLICY),
            evaluation_scope="FINAL",
            final_evaluation_protocol_version=_PROTOCOL_FINAL,
            judge_policy_version=_JUDGE_POLICY,
            authorization_id="auth_final_01",
        )
    with pytest.raises(ValidationError):
        FinalEvaluationRequest(
            final_evaluation_id="final_eval_01",
            frozen_champion=_make_champion(judge_policy_version=_JUDGE_POLICY),
            frozen_baseline=_make_baseline(judge_policy_version="other_policy_v2"),
            evaluation_scope="FINAL",
            final_evaluation_protocol_version=_PROTOCOL_FINAL,
            judge_policy_version=_JUDGE_POLICY,
            authorization_id="auth_final_01",
        )


def test_category_b_request_rejects_pair_mismatch_overrides_corruption_and_non_model() -> None:
    # Pair mismatch: identical freeze IDs across champion and baseline.
    with pytest.raises(ValidationError):
        FinalEvaluationRequest(
            final_evaluation_id="final_eval_01",
            frozen_champion=_make_champion(freeze_id="shared_freeze"),
            frozen_baseline=_make_baseline(baseline_freeze_id="shared_freeze"),
            evaluation_scope="FINAL",
            final_evaluation_protocol_version=_PROTOCOL_FINAL,
            judge_policy_version=_JUDGE_POLICY,
            authorization_id="auth_final_01",
        )

    # Caller-selected baseline requirement or authorization override injection rejected.
    base_payload = _make_final_request(with_baseline=False).model_dump()
    for extra_key, extra_val in (
        ("baseline_required", False),
        ("require_baseline", False),
        ("allow_final_test", True),
        ("override_policy", True),
        ("ignore_budget", True),
    ):
        injected = dict(base_payload)
        injected[extra_key] = extra_val
        with pytest.raises(ValidationError):
            FinalEvaluationRequest.model_validate(injected)

    # Corrupted nested champion / baseline constructed via model_construct.
    bad_champ = _make_champion().model_construct(
        candidate_reference=_make_champion().candidate_reference.model_construct(
            artifact_uri="wrong/uri.joblib"
        )
    )
    corrupted_req = _make_final_request(with_baseline=False).model_copy(
        update={"frozen_champion": bad_champ}
    )
    with pytest.raises(ValidationError):
        validate_final_evaluation_request(corrupted_req)

    bad_base = _make_baseline().model_construct(dataset_fingerprint="not_sha")
    corrupted_req_base = _make_final_request(with_baseline=True).model_copy(
        update={"frozen_baseline": bad_base}
    )
    with pytest.raises(ValidationError):
        validate_final_evaluation_request(corrupted_req_base)

    # Non-model helper rejection with controlled static message.
    with pytest.raises(FinalEvaluationContractValidationError) as exc_info:
        validate_final_evaluation_request({"secret_token": "DO_NOT_LEAK"})  # type: ignore[arg-type]
    assert "DO_NOT_LEAK" not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Category C — Initial campaign requests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2])
def test_category_c_initial_request_accepts_attempts_1_and_2(attempt: int) -> None:
    req = _make_final_request(
        initial=True,
        champion=_make_champion(attempt=attempt, decision_threshold=0.5, initial=True),
        baseline=_make_baseline(attempt=attempt, decision_threshold=0.5, initial=True),
    )
    assert isinstance(req, InitialCampaignFinalEvaluationRequest)
    assert validate_initial_campaign_final_evaluation_request(req) == req
    assert validate_final_evaluation_request(req) == req
    assert (
        InitialCampaignFinalEvaluationRequest.model_validate_json(
            req.model_dump_json()
        )
        == req
    )


@pytest.mark.parametrize("attempt", [3, 10000])
def test_category_c_initial_request_rejects_attempts_above_2(attempt: int) -> None:
    with pytest.raises(ValidationError):
        InitialCampaignFinalEvaluationRequest(
            final_evaluation_id="final_eval_01",
            frozen_champion=_make_champion(attempt=attempt, initial=False),
            frozen_baseline=_make_baseline(attempt=1, initial=True),
            evaluation_scope="FINAL",
            final_evaluation_protocol_version=_PROTOCOL_FINAL,
            judge_policy_version=_JUDGE_POLICY,
            authorization_id="auth_final_01",
        )


def test_category_c_initial_request_requires_baseline_and_general_to_initial_conversion() -> None:
    # Missing or explicit null baseline rejected under initial policy.
    no_base_payload = _make_final_request(with_baseline=False).model_dump()
    with pytest.raises(ValidationError):
        InitialCampaignFinalEvaluationRequest.model_validate(no_base_payload)

    general_no_base = _make_final_request(initial=False, with_baseline=False)
    with pytest.raises(ValidationError):
        InitialCampaignFinalEvaluationRequest.model_validate(general_no_base)
    with pytest.raises(ValidationError):
        validate_initial_campaign_final_evaluation_request(general_no_base)

    # Valid general request converts safely into InitialCampaignFinalEvaluationRequest.
    general_valid = _make_final_request(initial=False, with_baseline=True)
    converted = InitialCampaignFinalEvaluationRequest.model_validate(general_valid)
    assert isinstance(converted, InitialCampaignFinalEvaluationRequest)
    assert isinstance(converted.frozen_champion, InitialCampaignFrozenChampion)
    assert isinstance(converted.frozen_baseline, InitialCampaignFrozenBaseline)


@pytest.mark.parametrize(
    ("target_role", "field_kind", "bad_value"),
    [
        ("champion", "threshold", 0.75),
        ("baseline", "threshold", 0.75),
        ("champion", "attempt", 3),
        ("baseline", "attempt", 3),
    ],
)
def test_category_c_initial_request_isolated_corruption_and_json_erasure(
    target_role: str,
    field_kind: str,
    bad_value: Any,
) -> None:
    init_champ = _make_champion(attempt=1, decision_threshold=0.5, initial=True)
    init_base = _make_baseline(attempt=1, decision_threshold=0.5, initial=True)
    init_req = _make_final_request(
        initial=True, champion=init_champ, baseline=init_base
    )

    if field_kind == "threshold":
        if target_role == "champion":
            corrupt_sub = init_champ.model_copy(update={"decision_threshold": bad_value})
            corrupt_req = init_req.model_copy(update={"frozen_champion": corrupt_sub})
        else:
            corrupt_sub = init_base.model_copy(update={"decision_threshold": bad_value})
            corrupt_req = init_req.model_copy(update={"frozen_baseline": corrupt_sub})
    else:
        if target_role == "champion":
            ident = init_champ.candidate_reference.identity.model_copy(
                update={"attempt": bad_value}
            )
            bad_uri = (
                f"{ident.campaign_id}/{ident.experiment_id}/"
                f"attempt_{bad_value:03d}/pipeline.joblib"
            )
            ref = init_champ.candidate_reference.model_copy(
                update={"identity": ident, "artifact_uri": bad_uri}
            )
            corrupt_sub = init_champ.model_copy(update={"candidate_reference": ref})
            corrupt_req = init_req.model_copy(update={"frozen_champion": corrupt_sub})
        else:
            ident = init_base.candidate_reference.identity.model_copy(
                update={"attempt": bad_value}
            )
            bad_uri = (
                f"{ident.campaign_id}/{ident.experiment_id}/"
                f"attempt_{bad_value:03d}/pipeline.joblib"
            )
            ref = init_base.candidate_reference.model_copy(
                update={"identity": ident, "artifact_uri": bad_uri}
            )
            corrupt_sub = init_base.model_copy(update={"candidate_reference": ref})
            corrupt_req = init_req.model_copy(update={"frozen_baseline": corrupt_sub})

    # Boundaries 1-5: general Python wrap, general helper, initial validate, initial helper, nested wrapper.
    with pytest.raises(ValidationError):
        FinalEvaluationRequest.model_validate(corrupt_req)
    with pytest.raises(ValidationError):
        validate_final_evaluation_request(corrupt_req)
    with pytest.raises(ValidationError):
        InitialCampaignFinalEvaluationRequest.model_validate(corrupt_req)
    with pytest.raises(ValidationError):
        validate_initial_campaign_final_evaluation_request(corrupt_req)
    with pytest.raises(ValidationError):
        _RequestWrapper(request=corrupt_req)

    raw_json = corrupt_req.model_dump_json()
    # Boundary 6: direct specialized JSON reconstruction rejects.
    with pytest.raises(ValidationError):
        InitialCampaignFinalEvaluationRequest.model_validate_json(raw_json)

    # Boundary 7: General JSON accepts attempt=3 or symmetric 0.75 (JSON type erasure),
    # while asymmetric 0.75 vs 0.5 is rejected by champion-baseline pair threshold parity.
    if field_kind == "attempt":
        accepted = FinalEvaluationRequest.model_validate_json(raw_json)
        assert type(accepted) is FinalEvaluationRequest
    else:
        with pytest.raises(ValidationError):
            FinalEvaluationRequest.model_validate_json(raw_json)
        paired_json = _make_final_request(
            initial=False,
            champion=_make_champion(decision_threshold=bad_value),
            baseline=_make_baseline(decision_threshold=bad_value),
        ).model_dump_json()
        accepted = FinalEvaluationRequest.model_validate_json(paired_json)
        assert type(accepted) is FinalEvaluationRequest
        with pytest.raises(ValidationError):
            InitialCampaignFinalEvaluationRequest.model_validate_json(paired_json)


# ---------------------------------------------------------------------------
# Category D — Private final record validity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("execution_status", "verdict", "campaign_terminal_status"),
    _VALID_DECISION_COMBINATIONS,
)
def test_category_d_valid_private_records_all_valid_combinations(
    execution_status: str,
    verdict: str,
    campaign_terminal_status: str,
) -> None:
    if execution_status == "REJECTED":
        ds = None
        champ_sha = None
        base_sha = None
        gates = (
            _make_gate(
                gate_id="G11_AUTHORIZATION",
                outcome="FAIL" if verdict == "FAIL" else "INCONCLUSIVE",
                blocking=True,
                feedback_code="FINAL_EVALUATION_NOT_AUTHORIZED",
            ),
        )
    elif execution_status == "FAILED":
        ds = _FINAL_DATASET_SHA
        champ_sha = None
        base_sha = None
        gates = (
            _make_gate(
                gate_id="G07_DATASET",
                outcome="PASS",
                blocking=True,
            ),
        )
    else:
        ds = _FINAL_DATASET_SHA
        champ_sha = _CHAMP_METRICS_SHA
        base_sha = _BASE_METRICS_SHA
        gates = None

    rec = _make_private_record(
        execution_status=execution_status,
        verdict=verdict,
        campaign_terminal_status=campaign_terminal_status,
        final_dataset_identity=ds,
        champion_metrics_report_sha256=champ_sha,
        baseline_metrics_report_sha256=base_sha,
        gate_results=gates,
    )
    assert validate_private_final_evaluation_record(rec) == rec
    assert PrivateFinalEvaluationRecord.model_validate(rec.model_dump()) == rec
    assert (
        PrivateFinalEvaluationRecord.model_validate_json(rec.model_dump_json()) == rec
    )


def test_category_d_baseline_absent_failed_partial_and_strict_tuple_immutability() -> None:
    rec_no_base = _make_private_record(
        with_baseline=False,
        execution_status="COMPLETED",
        verdict="PASS",
        campaign_terminal_status="FINAL_APPROVED",
    )
    assert rec_no_base.frozen_baseline is None
    assert rec_no_base.baseline_metrics_report_sha256 is None

    rec_failed_partial = _make_private_record(
        execution_status="FAILED",
        verdict="INCONCLUSIVE",
        campaign_terminal_status="FINAL_FAILED_OR_UNKNOWN",
        final_dataset_identity=_FINAL_DATASET_SHA,
        champion_metrics_report_sha256=_CHAMP_METRICS_SHA,
        baseline_metrics_report_sha256=None,
        gate_results=(
            _make_gate(
                gate_id="F04_PERFORMANCE",
                outcome="FAIL",
                blocking=True,
                feedback_code="PERFORMANCE_GATE_FAILED",
            ),
        ),
        feedback_codes=(
            "PERFORMANCE_GATE_FAILED",
            "FINAL_EVALUATION_INTERRUPTED",
            "FINAL_FAILED_OR_UNKNOWN",
        ),
    )
    assert isinstance(rec_failed_partial.feedback_codes, tuple)
    assert isinstance(rec_failed_partial.gate_results, tuple)

    with pytest.raises(ValidationError):
        rec_no_base.feedback_codes = ("FINAL_REJECTED",)  # type: ignore[misc]

    # Python mode rejects raw list for tuple fields.
    raw = rec_no_base.model_dump()
    raw["feedback_codes"] = list(raw["feedback_codes"])
    with pytest.raises(ValidationError):
        PrivateFinalEvaluationRecord.model_validate(raw)


# ---------------------------------------------------------------------------
# Category E — Decision matrix exhaustiveness (36 combinations x 2 models)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("execution_status", "verdict", "campaign_terminal_status"),
    _ALL_DECISION_COMBINATIONS,
)
def test_category_e_decision_matrix_exhaustiveness_private_and_public(
    execution_status: str,
    verdict: str,
    campaign_terminal_status: str,
) -> None:
    is_valid_combo = (
        execution_status,
        verdict,
        campaign_terminal_status,
    ) in _VALID_DECISION_COMBINATIONS

    if execution_status == "REJECTED":
        ds = None
        champ_sha = None
        base_sha = None
    else:
        ds = _FINAL_DATASET_SHA
        champ_sha = _CHAMP_METRICS_SHA
        base_sha = _BASE_METRICS_SHA

    if campaign_terminal_status == "FINAL_APPROVED":
        gates = (_make_gate(gate_id="F04_PERFORMANCE", outcome="PASS", blocking=True),)
        codes: tuple[str, ...] = ("FINAL_APPROVED",)
    elif campaign_terminal_status == "FINAL_REJECTED":
        gates = (
            _make_gate(
                gate_id="G03_ARTIFACT",
                outcome="FAIL",
                blocking=True,
                feedback_code="ARTIFACT_INTEGRITY_FAILED",
            ),
        )
        codes = ("ARTIFACT_INTEGRITY_FAILED", "FINAL_REJECTED")
    elif campaign_terminal_status == "FINAL_INCONCLUSIVE":
        gates = (
            _make_gate(
                gate_id="G12_LEAKAGE",
                outcome="INCONCLUSIVE",
                blocking=True,
                feedback_code="LEAKAGE_EVIDENCE_INCOMPLETE",
            ),
        )
        codes = ("LEAKAGE_EVIDENCE_INCOMPLETE", "FINAL_INCONCLUSIVE")
    else:
        gates = ()
        codes = ("FINAL_EVALUATION_FAILED", "FINAL_FAILED_OR_UNKNOWN")

    if is_valid_combo:
        rec = _make_private_record(
            execution_status=execution_status,
            verdict=verdict,
            campaign_terminal_status=campaign_terminal_status,
            final_dataset_identity=ds,
            champion_metrics_report_sha256=champ_sha,
            baseline_metrics_report_sha256=base_sha,
            gate_results=gates,
            feedback_codes=codes,
        )
        pub = _make_public_result(
            execution_status=execution_status,
            verdict=verdict,
            campaign_terminal_status=campaign_terminal_status,
        )
        assert rec.campaign_terminal_status == campaign_terminal_status
        assert pub.campaign_terminal_status == campaign_terminal_status
    else:
        with pytest.raises(ValidationError):
            _make_private_record(
                execution_status=execution_status,
                verdict=verdict,
                campaign_terminal_status=campaign_terminal_status,
                final_dataset_identity=ds,
                champion_metrics_report_sha256=champ_sha,
                baseline_metrics_report_sha256=base_sha,
                gate_results=gates,
                feedback_codes=codes,
            )
        with pytest.raises(ValidationError):
            _make_public_result(
                execution_status=execution_status,
                verdict=verdict,
                campaign_terminal_status=campaign_terminal_status,
            )


# ---------------------------------------------------------------------------
# Category F — Private evidence consistency
# ---------------------------------------------------------------------------


def test_category_f_private_evidence_rules_and_structural_validation() -> None:
    # Missing final_dataset_identity on COMPLETED.
    with pytest.raises(ValidationError):
        _make_private_record(final_dataset_identity=None)

    # Missing final_dataset_identity when champion report hash is present on FAILED.
    with pytest.raises(ValidationError):
        _make_private_record(
            execution_status="FAILED",
            verdict="INCONCLUSIVE",
            campaign_terminal_status="FINAL_FAILED_OR_UNKNOWN",
            final_dataset_identity=None,
            champion_metrics_report_sha256=_CHAMP_METRICS_SHA,
            baseline_metrics_report_sha256=None,
            gate_results=(),
            feedback_codes=("FINAL_EVALUATION_FAILED", "FINAL_FAILED_OR_UNKNOWN"),
        )

    # Missing champion_metrics_report_sha256 on COMPLETED.
    with pytest.raises(ValidationError):
        _make_private_record(champion_metrics_report_sha256=None)

    # Missing baseline_metrics_report_sha256 on COMPLETED when frozen_baseline is present.
    with pytest.raises(ValidationError):
        _make_private_record(with_baseline=True, baseline_metrics_report_sha256=None)

    # baseline_metrics_report_sha256 without frozen_baseline.
    with pytest.raises(ValidationError):
        PrivateFinalEvaluationRecord(
            final_evaluation_id="final_eval_01",
            frozen_champion=_make_champion(),
            frozen_baseline=None,
            evaluation_scope="FINAL",
            final_evaluation_protocol_version=_PROTOCOL_FINAL,
            judge_policy_version=_JUDGE_POLICY,
            execution_status="COMPLETED",
            verdict="PASS",
            campaign_terminal_status="FINAL_APPROVED",
            final_dataset_identity=_FINAL_DATASET_SHA,
            champion_metrics_report_sha256=_CHAMP_METRICS_SHA,
            baseline_metrics_report_sha256=_BASE_METRICS_SHA,
            gate_results=(_make_gate(),),
            feedback_codes=("FINAL_APPROVED",),
            audit_reference="audit_final_01",
        )

    # REJECTED record containing final_dataset_identity or empirical report hashes.
    for ds_val, c_val, b_val in (
        (_FINAL_DATASET_SHA, None, None),
        (_FINAL_DATASET_SHA, _CHAMP_METRICS_SHA, None),
        (_FINAL_DATASET_SHA, None, _BASE_METRICS_SHA),
    ):
        with pytest.raises(ValidationError):
            _make_private_record(
                execution_status="REJECTED",
                verdict="FAIL",
                campaign_terminal_status="FINAL_REJECTED",
                final_dataset_identity=ds_val,
                champion_metrics_report_sha256=c_val,
                baseline_metrics_report_sha256=b_val,
                gate_results=(
                    _make_gate(
                        gate_id="G11_AUTHORIZATION",
                        outcome="FAIL",
                        blocking=True,
                        feedback_code="FINAL_EVALUATION_NOT_AUTHORIZED",
                    ),
                ),
            )

    # Invalid SHA-256 digest syntax and invalid duration_seconds and extra fields.
    for bad_field, bad_val in (
        ("final_dataset_identity", "SHORT_HEX"),
        ("champion_metrics_report_sha256", "Z" * 64),
        ("duration_seconds", -0.1),
        ("duration_seconds", float("nan")),
        ("duration_seconds", float("inf")),
        ("duration_seconds", True),
        ("extra_unexpected", "x"),
    ):
        payload = _make_private_record().model_dump()
        payload[bad_field] = bad_val
        with pytest.raises(ValidationError):
            PrivateFinalEvaluationRecord.model_validate(payload)

    # Corrupted nested gate rejected on revalidation.
    bad_gate = _make_gate().model_construct(
        gate_id="G03_ARTIFACT",
        outcome="FAIL",
        blocking=True,
        feedback_code="PERFORMANCE_GATE_FAILED",
    )
    corrupt_rec = _make_private_record().model_copy(
        update={"gate_results": (bad_gate,)}
    )
    with pytest.raises(ValidationError):
        validate_private_final_evaluation_record(corrupt_rec)


# ---------------------------------------------------------------------------
# Category G — Private gate and feedback consistency
# ---------------------------------------------------------------------------


def test_category_g_gate_and_feedback_consistency_rules() -> None:
    # Empty feedback_codes.
    with pytest.raises(ValidationError):
        _make_private_record(feedback_codes=())

    # Duplicate feedback_codes.
    with pytest.raises(ValidationError):
        _make_private_record(feedback_codes=("FINAL_APPROVED", "FINAL_APPROVED"))

    # Duplicate gate_id values.
    with pytest.raises(ValidationError):
        _make_private_record(
            gate_results=(
                _make_gate(gate_id="G07_DATASET", outcome="PASS", blocking=True),
                _make_gate(gate_id="G07_DATASET", outcome="PASS", blocking=True),
            )
        )

    # Missing, multiple, or contradictory terminal feedback codes.
    with pytest.raises(ValidationError):
        _make_private_record(
            execution_status="COMPLETED",
            verdict="FAIL",
            campaign_terminal_status="FINAL_REJECTED",
            gate_results=(
                _make_gate(
                    gate_id="F04_PERFORMANCE",
                    outcome="FAIL",
                    blocking=True,
                    feedback_code="PERFORMANCE_GATE_FAILED",
                ),
            ),
            feedback_codes=("PERFORMANCE_GATE_FAILED",),
        )
    with pytest.raises(ValidationError):
        _make_private_record(
            execution_status="COMPLETED",
            verdict="FAIL",
            campaign_terminal_status="FINAL_REJECTED",
            gate_results=(
                _make_gate(
                    gate_id="F04_PERFORMANCE",
                    outcome="FAIL",
                    blocking=True,
                    feedback_code="PERFORMANCE_GATE_FAILED",
                ),
            ),
            feedback_codes=(
                "PERFORMANCE_GATE_FAILED",
                "FINAL_REJECTED",
                "FINAL_INCONCLUSIVE",
            ),
        )
    with pytest.raises(ValidationError):
        _make_private_record(
            execution_status="COMPLETED",
            verdict="FAIL",
            campaign_terminal_status="FINAL_REJECTED",
            gate_results=(
                _make_gate(
                    gate_id="F04_PERFORMANCE",
                    outcome="FAIL",
                    blocking=True,
                    feedback_code="PERFORMANCE_GATE_FAILED",
                ),
            ),
            feedback_codes=("PERFORMANCE_GATE_FAILED", "FINAL_APPROVED"),
        )

    # Missing non-null gate feedback_code in aggregate feedback_codes.
    with pytest.raises(ValidationError):
        _make_private_record(
            execution_status="COMPLETED",
            verdict="FAIL",
            campaign_terminal_status="FINAL_REJECTED",
            gate_results=(
                _make_gate(
                    gate_id="F04_PERFORMANCE",
                    outcome="FAIL",
                    blocking=True,
                    feedback_code="PERFORMANCE_GATE_FAILED",
                ),
            ),
            feedback_codes=("FINAL_REJECTED",),
        )


def test_category_g_approval_rejection_inconclusive_and_failed_gate_rules() -> None:
    # FINAL_APPROVED without gates.
    with pytest.raises(ValidationError):
        _make_private_record(gate_results=(), feedback_codes=("FINAL_APPROVED",))

    # FINAL_APPROVED with non-blocking PASS only (no blocking PASS).
    with pytest.raises(ValidationError):
        _make_private_record(
            gate_results=(
                _make_gate(gate_id="G07_DATASET", outcome="PASS", blocking=False),
            ),
            feedback_codes=("FINAL_APPROVED",),
        )

    # FINAL_APPROVED with blocking NOT_APPLICABLE.
    with pytest.raises(ValidationError):
        _make_private_record(
            gate_results=(
                _make_gate(gate_id="G07_DATASET", outcome="PASS", blocking=True),
                _make_gate(
                    gate_id="F05_BASELINE_COMPARISON",
                    outcome="NOT_APPLICABLE",
                    blocking=True,
                ),
            ),
            feedback_codes=("FINAL_APPROVED",),
        )

    # FINAL_APPROVED with blocking FAIL or INCONCLUSIVE.
    with pytest.raises(ValidationError):
        _make_private_record(
            gate_results=(
                _make_gate(gate_id="G07_DATASET", outcome="PASS", blocking=True),
                _make_gate(
                    gate_id="F04_PERFORMANCE",
                    outcome="FAIL",
                    blocking=True,
                    feedback_code="PERFORMANCE_GATE_FAILED",
                ),
            ),
            feedback_codes=("PERFORMANCE_GATE_FAILED", "FINAL_APPROVED"),
        )
    with pytest.raises(ValidationError):
        _make_private_record(
            gate_results=(
                _make_gate(gate_id="G07_DATASET", outcome="PASS", blocking=True),
                _make_gate(
                    gate_id="G12_LEAKAGE",
                    outcome="INCONCLUSIVE",
                    blocking=True,
                    feedback_code="LEAKAGE_EVIDENCE_INCOMPLETE",
                ),
            ),
            feedback_codes=("LEAKAGE_EVIDENCE_INCOMPLETE", "FINAL_APPROVED"),
        )

    # FINAL_REJECTED without blocking FAIL.
    with pytest.raises(ValidationError):
        _make_private_record(
            execution_status="COMPLETED",
            verdict="FAIL",
            campaign_terminal_status="FINAL_REJECTED",
            gate_results=(
                _make_gate(
                    gate_id="F04_PERFORMANCE",
                    outcome="FAIL",
                    blocking=False,
                    feedback_code="PERFORMANCE_GATE_FAILED",
                ),
            ),
            feedback_codes=("PERFORMANCE_GATE_FAILED", "FINAL_REJECTED"),
        )

    # FINAL_INCONCLUSIVE with blocking FAIL.
    with pytest.raises(ValidationError):
        _make_private_record(
            execution_status="COMPLETED",
            verdict="INCONCLUSIVE",
            campaign_terminal_status="FINAL_INCONCLUSIVE",
            gate_results=(
                _make_gate(
                    gate_id="F04_PERFORMANCE",
                    outcome="FAIL",
                    blocking=True,
                    feedback_code="PERFORMANCE_GATE_FAILED",
                ),
            ),
            feedback_codes=("PERFORMANCE_GATE_FAILED", "FINAL_INCONCLUSIVE"),
        )


# ---------------------------------------------------------------------------
# Category H — Initial campaign private records
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("target_role", "field_kind", "bad_value"),
    [
        ("champion", "attempt", 3),
        ("baseline", "attempt", 3),
        ("champion", "threshold", 0.75),
        ("baseline", "threshold", 0.75),
    ],
)
def test_category_h_initial_private_record_widening_and_json_characterization(
    target_role: str,
    field_kind: str,
    bad_value: Any,
) -> None:
    init_champ = _make_champion(attempt=1, decision_threshold=0.5, initial=True)
    init_base = _make_baseline(attempt=1, decision_threshold=0.5, initial=True)
    init_rec = _make_private_record(
        initial=True, champion=init_champ, baseline=init_base
    )

    if field_kind == "threshold":
        if target_role == "champion":
            corrupt_sub = init_champ.model_copy(update={"decision_threshold": bad_value})
            corrupt_rec = init_rec.model_copy(update={"frozen_champion": corrupt_sub})
        else:
            corrupt_sub = init_base.model_copy(update={"decision_threshold": bad_value})
            corrupt_rec = init_rec.model_copy(update={"frozen_baseline": corrupt_sub})
    else:
        if target_role == "champion":
            ident = init_champ.candidate_reference.identity.model_copy(
                update={"attempt": bad_value}
            )
            bad_uri = (
                f"{ident.campaign_id}/{ident.experiment_id}/"
                f"attempt_{bad_value:03d}/pipeline.joblib"
            )
            ref = init_champ.candidate_reference.model_copy(
                update={"identity": ident, "artifact_uri": bad_uri}
            )
            corrupt_sub = init_champ.model_copy(update={"candidate_reference": ref})
            corrupt_rec = init_rec.model_copy(update={"frozen_champion": corrupt_sub})
        else:
            ident = init_base.candidate_reference.identity.model_copy(
                update={"attempt": bad_value}
            )
            bad_uri = (
                f"{ident.campaign_id}/{ident.experiment_id}/"
                f"attempt_{bad_value:03d}/pipeline.joblib"
            )
            ref = init_base.candidate_reference.model_copy(
                update={"identity": ident, "artifact_uri": bad_uri}
            )
            corrupt_sub = init_base.model_copy(update={"candidate_reference": ref})
            corrupt_rec = init_rec.model_copy(update={"frozen_baseline": corrupt_sub})

    with pytest.raises(ValidationError):
        PrivateFinalEvaluationRecord.model_validate(corrupt_rec)
    with pytest.raises(ValidationError):
        validate_private_final_evaluation_record(corrupt_rec)
    with pytest.raises(ValidationError):
        InitialCampaignPrivateFinalEvaluationRecord.model_validate(corrupt_rec)
    with pytest.raises(ValidationError):
        validate_initial_campaign_private_final_evaluation_record(corrupt_rec)
    with pytest.raises(ValidationError):
        _PrivateRecordWrapper(record=corrupt_rec)

    raw_json = corrupt_rec.model_dump_json()
    with pytest.raises(ValidationError):
        InitialCampaignPrivateFinalEvaluationRecord.model_validate_json(raw_json)

    if field_kind == "attempt":
        general_rec = PrivateFinalEvaluationRecord.model_validate_json(raw_json)
        assert type(general_rec) is PrivateFinalEvaluationRecord
    else:
        with pytest.raises(ValidationError):
            PrivateFinalEvaluationRecord.model_validate_json(raw_json)
        paired_json = _make_private_record(
            initial=False,
            champion=_make_champion(decision_threshold=bad_value),
            baseline=_make_baseline(decision_threshold=bad_value),
        ).model_dump_json()
        general_rec = PrivateFinalEvaluationRecord.model_validate_json(paired_json)
        assert type(general_rec) is PrivateFinalEvaluationRecord
        with pytest.raises(ValidationError):
            InitialCampaignPrivateFinalEvaluationRecord.model_validate_json(
                paired_json
            )


def test_category_h_initial_private_record_missing_baseline_and_valid_conversion() -> None:
    general_no_base = _make_private_record(initial=False, with_baseline=False)
    with pytest.raises(ValidationError):
        InitialCampaignPrivateFinalEvaluationRecord.model_validate(general_no_base)
    with pytest.raises(ValidationError):
        validate_initial_campaign_private_final_evaluation_record(general_no_base)

    general_valid = _make_private_record(initial=False, with_baseline=True)
    converted = InitialCampaignPrivateFinalEvaluationRecord.model_validate(general_valid)
    assert isinstance(converted, InitialCampaignPrivateFinalEvaluationRecord)
    assert (
        validate_initial_campaign_private_final_evaluation_record(converted)
        == converted
    )


# ---------------------------------------------------------------------------
# Category I — Public terminal projection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("execution_status", "verdict", "campaign_terminal_status"),
    _VALID_DECISION_COMBINATIONS,
)
def test_category_i_valid_public_terminal_projections(
    execution_status: str,
    verdict: str,
    campaign_terminal_status: str,
) -> None:
    pub = _make_public_result(
        execution_status=execution_status,
        verdict=verdict,
        campaign_terminal_status=campaign_terminal_status,
    )
    assert set(PublicFinalEvaluationResult.model_fields.keys()) == {
        "schema_version",
        "campaign_id",
        "freeze_id",
        "final_evaluation_id",
        "artifact_id",
        "artifact_sha256",
        "final_evaluation_protocol_version",
        "execution_status",
        "verdict",
        "campaign_terminal_status",
        "feedback_codes",
        "audit_reference",
    }
    assert validate_public_final_evaluation_result(pub) == pub
    assert PublicFinalEvaluationResult.model_validate(pub.model_dump()) == pub
    assert PublicFinalEvaluationResult.model_validate_json(pub.model_dump_json()) == pub
    with pytest.raises(ValidationError):
        pub.campaign_terminal_status = "FINAL_REJECTED"  # type: ignore[misc]


def test_category_i_public_rejects_bad_feedback_codes_lists_and_corruption() -> None:
    for bad_codes in (
        (),
        ("FINAL_APPROVED", "FINAL_REJECTED"),
        ("FINAL_REJECTED",),
        ("PERFORMANCE_GATE_FAILED",),
        ("FINAL_EVALUATION_NOT_AUTHORIZED",),
        ("ALL_REQUIRED_GATES_PASSED",),
    ):
        with pytest.raises(ValidationError):
            _make_public_result(feedback_codes=bad_codes)

    raw = _make_public_result().model_dump()
    raw["feedback_codes"] = ["FINAL_APPROVED"]
    with pytest.raises(ValidationError):
        PublicFinalEvaluationResult.model_validate(raw)

    corrupt = _make_public_result().model_construct(feedback_codes=("FINAL_REJECTED",))
    with pytest.raises(ValidationError):
        validate_public_final_evaluation_result(corrupt)


# ---------------------------------------------------------------------------
# Category J — Request-to-private-record correspondence
# ---------------------------------------------------------------------------


def test_category_j_valid_request_private_binding_general_and_initial() -> None:
    req_gen = _make_final_request(initial=False, with_baseline=False)
    rec_gen = _make_private_record(initial=False, with_baseline=False)
    assert validate_final_request_private_record_binding(req_gen, rec_gen) is None

    req_init = _make_final_request(initial=True, with_baseline=True)
    rec_init = _make_private_record(initial=True, with_baseline=True)
    assert validate_final_request_private_record_binding(req_init, rec_init) is None
    assert (
        validate_initial_campaign_final_request_private_record_binding(
            req_init, rec_init
        )
        is None
    )

    # Declared-field equivalence permitted across base and initial subclasses when initial policy holds.
    assert (
        validate_initial_campaign_final_request_private_record_binding(
            _make_final_request(initial=False, with_baseline=True),
            _make_private_record(initial=False, with_baseline=True),
        )
        is None
    )


def test_category_j_request_private_binding_rejects_all_mismatches() -> None:
    req = _make_final_request(with_baseline=True)
    rec = _make_private_record(with_baseline=True)

    # Baseline presence asymmetry (both directions).
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_final_request_private_record_binding(
            _make_final_request(with_baseline=True),
            _make_private_record(with_baseline=False),
        )
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_final_request_private_record_binding(
            _make_final_request(with_baseline=False),
            _make_private_record(with_baseline=True),
        )

    # Top-level envelope mismatches.
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_final_request_private_record_binding(
            req,
            _make_private_record(final_evaluation_id="final_eval_other"),
        )
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_final_request_private_record_binding(
            req,
            _make_private_record(final_evaluation_protocol_version="final_proto_v2"),
        )
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_final_request_private_record_binding(
            req,
            _make_private_record(
                champion=_make_champion(judge_policy_version="policy_v2"),
                baseline=_make_baseline(judge_policy_version="policy_v2"),
                judge_policy_version="policy_v2",
            ),
        )
    rec_schema2 = rec.model_copy(update={"schema_version": "2.0.0"})
    with pytest.raises(ValidationError):
        validate_final_request_private_record_binding(req, rec_schema2)

    # Champion field mismatches paired consistently across record champion/baseline where pair-bound.
    champ_mismatch_recs = (
        _make_private_record(champion=_make_champion(freeze_id="freeze_champ_02")),
        _make_private_record(
            champion=_make_champion(campaign_id="camp_beta"),
            baseline=_make_baseline(campaign_id="camp_beta"),
        ),
        _make_private_record(champion=_make_champion(run_id="run_champ_02")),
        _make_private_record(champion=_make_champion(experiment_id="exp_champ_02")),
        _make_private_record(champion=_make_champion(attempt=2)),
        _make_private_record(champion=_make_champion(artifact_id="art_champ_02")),
        _make_private_record(champion=_make_champion(artifact_sha256="9" * 64)),
        _make_private_record(champion=_make_champion(provenance_sha256="8" * 64)),
        _make_private_record(
            champion=_make_champion(split_manifest_id="7" * 64),
            baseline=_make_baseline(split_manifest_id="7" * 64),
        ),
        _make_private_record(
            champion=_make_champion(dataset_fingerprint="6" * 64),
            baseline=_make_baseline(dataset_fingerprint="6" * 64),
        ),
        _make_private_record(
            champion=_make_champion(validation_evaluation_id="val_eval_champ_02")
        ),
        _make_private_record(
            champion=_make_champion(selection_policy_version="sel_policy_v2")
        ),
        _make_private_record(
            champion=_make_champion(decision_threshold=0.6),
            baseline=_make_baseline(decision_threshold=0.6),
        ),
        _make_private_record(
            champion=_make_champion(frozen_at_utc="2026-12-17T10:00:00Z")
        ),
    )
    for bad_rec in champ_mismatch_recs:
        with pytest.raises(FinalEvaluationContractValidationError):
            validate_final_request_private_record_binding(req, bad_rec)

    # Baseline field mismatches.
    base_mismatch_recs = (
        _make_private_record(baseline=_make_baseline(baseline_freeze_id="freeze_base_02")),
        _make_private_record(baseline=_make_baseline(run_id="run_base_02")),
        _make_private_record(baseline=_make_baseline(experiment_id="exp_base_02")),
        _make_private_record(baseline=_make_baseline(attempt=2)),
        _make_private_record(baseline=_make_baseline(artifact_id="art_base_02")),
        _make_private_record(baseline=_make_baseline(artifact_sha256="4" * 64)),
        _make_private_record(baseline=_make_baseline(provenance_sha256="5" * 64)),
        _make_private_record(
            baseline=_make_baseline(validation_evaluation_id="val_eval_base_02")
        ),
        _make_private_record(
            baseline=_make_baseline(frozen_at_utc="2026-12-17T10:05:00Z")
        ),
    )
    for bad_rec in base_mismatch_recs:
        with pytest.raises(FinalEvaluationContractValidationError):
            validate_final_request_private_record_binding(req, bad_rec)

    # Corrupted nested model rejected and invalid non-model inputs rejected.
    corrupt_req = req.model_copy(
        update={
            "frozen_champion": req.frozen_champion.model_construct(
                decision_threshold=1.5
            )
        }
    )
    with pytest.raises(ValidationError):
        validate_final_request_private_record_binding(corrupt_req, rec)

    with pytest.raises(FinalEvaluationContractValidationError):
        validate_final_request_private_record_binding("not_req", rec)  # type: ignore[arg-type]
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_final_request_private_record_binding(req, "not_rec")  # type: ignore[arg-type]
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_initial_campaign_final_request_private_record_binding(
            "not_req", rec  # type: ignore[arg-type]
        )


# ---------------------------------------------------------------------------
# Category K — Private-to-public correspondence
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("execution_status", "verdict", "campaign_terminal_status"),
    _VALID_DECISION_COMBINATIONS,
)
def test_category_k_valid_private_public_binding_across_all_decisions(
    execution_status: str,
    verdict: str,
    campaign_terminal_status: str,
) -> None:
    ds = None if execution_status == "REJECTED" else _FINAL_DATASET_SHA
    c_sha = None if execution_status != "COMPLETED" else _CHAMP_METRICS_SHA
    b_sha = None if execution_status != "COMPLETED" else _BASE_METRICS_SHA
    gates = (
        (
            _make_gate(
                gate_id="G11_AUTHORIZATION",
                outcome="FAIL" if verdict == "FAIL" else "INCONCLUSIVE",
                blocking=True,
                feedback_code="FINAL_EVALUATION_NOT_AUTHORIZED",
            ),
        )
        if execution_status == "REJECTED"
        else None
    )
    rec = _make_private_record(
        initial=True,
        execution_status=execution_status,
        verdict=verdict,
        campaign_terminal_status=campaign_terminal_status,
        final_dataset_identity=ds,
        champion_metrics_report_sha256=c_sha,
        baseline_metrics_report_sha256=b_sha,
        gate_results=gates,
    )
    pub = _make_public_result(
        execution_status=execution_status,
        verdict=verdict,
        campaign_terminal_status=campaign_terminal_status,
    )
    assert validate_private_public_final_result_binding(rec, pub) is None
    assert (
        validate_initial_campaign_private_public_final_result_binding(rec, pub) is None
    )


def test_category_k_private_public_binding_rejects_mismatches_and_widening() -> None:
    rec = _make_private_record(initial=True)
    pub = _make_public_result()

    for override in (
        {"campaign_id": "camp_beta"},
        {"freeze_id": "freeze_champ_99"},
        {"final_evaluation_id": "final_eval_99"},
        {"artifact_id": "art_champ_99"},
        {"artifact_sha256": "0" * 64},
        {"final_evaluation_protocol_version": "final_proto_v9"},
        {"audit_reference": "audit_final_99"},
    ):
        bad_pub = _make_public_result(**override)
        with pytest.raises(FinalEvaluationContractValidationError):
            validate_private_public_final_result_binding(rec, bad_pub)

    # Decision / status mismatch against private record.
    rejected_rec = _make_private_record(
        execution_status="COMPLETED",
        verdict="FAIL",
        campaign_terminal_status="FINAL_REJECTED",
        gate_results=(
            _make_gate(
                gate_id="F04_PERFORMANCE",
                outcome="FAIL",
                blocking=True,
                feedback_code="PERFORMANCE_GATE_FAILED",
            ),
        ),
        feedback_codes=("PERFORMANCE_GATE_FAILED", "FINAL_REJECTED"),
    )
    assert rejected_rec.feedback_codes == ("PERFORMANCE_GATE_FAILED", "FINAL_REJECTED")
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_private_public_final_result_binding(rejected_rec, pub)
    # Matching public projection omits private detailed feedback codes.
    pub_rejected = _make_public_result(
        execution_status="COMPLETED",
        verdict="FAIL",
        campaign_terminal_status="FINAL_REJECTED",
    )
    assert validate_private_public_final_result_binding(rejected_rec, pub_rejected) is None

    # Specialized helper rejects general attempt=3 record.
    gen_attempt3_rec = _make_private_record(
        initial=False,
        with_baseline=False,
        champion=_make_champion(attempt=3, initial=False),
    )
    assert validate_private_public_final_result_binding(gen_attempt3_rec, pub) is None
    with pytest.raises(ValidationError):
        validate_initial_campaign_private_public_final_result_binding(
            gen_attempt3_rec, pub
        )

    # Non-model inputs.
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_private_public_final_result_binding("bad", pub)  # type: ignore[arg-type]
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_private_public_final_result_binding(rec, "bad")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Category L — Adversarial information leakage
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("field_name", "field_value"), _PROHIBITED_PUBLIC_FIELDS)
def test_category_l_public_result_rejects_prohibited_fields_python_and_json(
    field_name: str,
    field_value: Any,
) -> None:
    payload = _make_public_result().model_dump()
    payload[field_name] = field_value

    with pytest.raises(ValidationError):
        PublicFinalEvaluationResult.model_validate(payload)

    json_payload = json.loads(_make_public_result().model_dump_json())
    json_payload[field_name] = (
        list(field_value) if isinstance(field_value, tuple) else field_value
    )
    with pytest.raises(ValidationError):
        PublicFinalEvaluationResult.model_validate_json(json.dumps(json_payload))


def test_category_l_public_rejects_private_models_and_helpers_sanitize_errors() -> None:
    private_rec = _make_private_record(initial=True)
    gate = _make_gate()

    for extra_key, extra_obj in (
        ("private_record", private_rec),
        ("gate_results", (gate,)),
        ("frozen_champion", private_rec.frozen_champion),
        ("frozen_baseline", private_rec.frozen_baseline),
        ("champion_metrics_report_sha256", _CHAMP_METRICS_SHA),
    ):
        payload = _make_public_result().model_dump()
        payload[extra_key] = extra_obj
        with pytest.raises(ValidationError):
            PublicFinalEvaluationResult.model_validate(payload)

    # Confirm serialized JSON recursively exposes only the exact 12 allowlisted keys.
    pub = _make_public_result()
    decoded = json.loads(pub.model_dump_json())
    assert set(decoded.keys()) == {
        "schema_version",
        "campaign_id",
        "freeze_id",
        "final_evaluation_id",
        "artifact_id",
        "artifact_sha256",
        "final_evaluation_protocol_version",
        "execution_status",
        "verdict",
        "campaign_terminal_status",
        "feedback_codes",
        "audit_reference",
    }

    # Verify static controlled error messages exclude synthetic secret markers across all 10 helpers.
    secret = "SECRET_FINAL_TOKEN_XYZ_987"
    adversarial_input: Any = {"credentials": secret, "raw": secret}
    req = _make_final_request()
    rec = _make_private_record()

    helper_calls = (
        lambda: validate_final_gate_result(adversarial_input),
        lambda: validate_final_evaluation_request(adversarial_input),
        lambda: validate_initial_campaign_final_evaluation_request(adversarial_input),
        lambda: validate_private_final_evaluation_record(adversarial_input),
        lambda: validate_initial_campaign_private_final_evaluation_record(
            adversarial_input
        ),
        lambda: validate_public_final_evaluation_result(adversarial_input),
        lambda: validate_final_request_private_record_binding(adversarial_input, rec),
        lambda: validate_final_request_private_record_binding(req, adversarial_input),
        lambda: validate_initial_campaign_final_request_private_record_binding(
            adversarial_input, rec
        ),
        lambda: validate_initial_campaign_final_request_private_record_binding(
            req, adversarial_input
        ),
        lambda: validate_private_public_final_result_binding(adversarial_input, pub),
        lambda: validate_private_public_final_result_binding(rec, adversarial_input),
        lambda: validate_initial_campaign_private_public_final_result_binding(
            adversarial_input, pub
        ),
        lambda: validate_initial_campaign_private_public_final_result_binding(
            rec, adversarial_input
        ),
    )
    for call in helper_calls:
        with pytest.raises(FinalEvaluationContractValidationError) as exc_info:
            call()
        assert secret not in str(exc_info.value)


# ---------------------------------------------------------------------------
# Category M — Governance characterization
# ---------------------------------------------------------------------------


def test_category_m_contracts_do_not_enforce_runtime_governance_controls() -> None:
    # Demonstrates purely synthetic structural acceptance without runtime ledger,
    # registry, closure, disk artifact, dataset, or publication checks.
    synthetic_req = _make_final_request(
        with_baseline=False,
        authorization_id="unverified_auth_ref_01",
    )
    synthetic_rec = _make_private_record(
        with_baseline=False,
        final_dataset_identity="0" * 64,
        champion_metrics_report_sha256="9" * 64,
        gate_results=(
            _make_gate(
                gate_id="G07_DATASET",
                outcome="PASS",
                blocking=True,
                evidence_reference="unverified_ev_ref",
            ),
        ),
    )
    synthetic_pub = _make_public_result(audit_reference="audit_final_01")

    assert validate_final_evaluation_request(synthetic_req) == synthetic_req
    assert validate_private_final_evaluation_record(synthetic_rec) == synthetic_rec
    assert (
        validate_final_request_private_record_binding(synthetic_req, synthetic_rec)
        is None
    )
    assert (
        validate_private_public_final_result_binding(synthetic_rec, synthetic_pub)
        is None
    )

    # Duplicate request IDs and concurrent requests are structurally accepted repeatedly;
    # reservation, idempotency, closure, and holdout consumption remain runtime duties.
    assert (
        validate_final_evaluation_request(synthetic_req)
        == validate_final_evaluation_request(synthetic_req)
    )


# ---------------------------------------------------------------------------
# Category N — Regression and integration boundaries
# ---------------------------------------------------------------------------


def test_category_n_validation_and_final_scope_separation_and_no_runtime_io() -> None:
    champ = _make_champion()
    # Validation contracts still reject FINAL scope.
    val_identity = CandidateExecutionIdentity(
        campaign_id="camp_alpha",
        run_id="run_val_01",
        experiment_id="exp_val_01",
        attempt=1,
    )
    val_ref = CandidateArtifactReference(
        identity=val_identity,
        artifact_id="art_val_01",
        artifact_uri=canonical_artifact_uri(val_identity),
        artifact_sha256=_CHAMP_ART_SHA,
        provenance_sha256=_CHAMP_PROV_SHA,
        split_manifest_id=_SPLIT_SHA,
    )
    for model_cls, extra in (
        (
            JudgeRequest,
            {"evaluation_id": "e1", "evaluation_protocol_version": _PROTOCOL_VAL, "authorization_id": "a1"},
        ),
        (
            JudgeMetricsEnvelope,
            {
                "evaluation_id": "e1",
                "evaluation_protocol_version": _PROTOCOL_VAL,
                "evaluation_dataset_identity": _DATASET_FP,
                "judge_policy_version": _JUDGE_POLICY,
                "metrics_report_sha256": _CHAMP_METRICS_SHA,
            },
        ),
        (
            JudgeEvaluationAcknowledgement,
            {
                "evaluation_id": "e1",
                "evaluation_protocol_version": _PROTOCOL_VAL,
                "acknowledgement_status": "ACCEPTED",
                "audit_reference": "aud1",
            },
        ),
        (
            JudgeFeedbackRetrievalRequest,
            {"evaluation_id": "e1", "evaluation_protocol_version": _PROTOCOL_VAL, "authorization_id": "a1"},
        ),
        (
            JudgeFeedbackRetrievalResult,
            {
                "evaluation_id": "e1",
                "evaluation_protocol_version": _PROTOCOL_VAL,
                "retrieval_status": "PENDING",
                "audit_reference": "aud1",
            },
        ),
    ):
        with pytest.raises(ValidationError):
            model_cls(
                candidate_reference=val_ref,
                evaluation_scope="FINAL",
                **extra,
            )

    # Final contracts reject VALIDATION scope.
    req_payload = _make_final_request(champion=champ, with_baseline=False).model_dump()
    req_payload["evaluation_scope"] = "VALIDATION"
    with pytest.raises(ValidationError):
        FinalEvaluationRequest.model_validate(req_payload)

    rec_payload = _make_private_record(champion=champ, with_baseline=False).model_dump()
    rec_payload["evaluation_scope"] = "VALIDATION"
    with pytest.raises(ValidationError):
        PrivateFinalEvaluationRecord.model_validate(rec_payload)

    # PublicFinalEvaluationResult cannot substitute for JudgeFeedback or ReleasedValidationFeedback.
    pub = _make_public_result()
    with pytest.raises(ValueError):
        validate_judge_feedback(pub)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        validate_released_validation_feedback(pub)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(pub.model_dump())
    with pytest.raises(ValidationError):
        ReleasedValidationFeedback.model_validate(pub.model_dump())

    # Retry / retraining / override fields rejected on both request and public projection.
    for key in ("retry_allowed", "retry_final", "resume_optimization", "override_policy"):
        p_req = _make_final_request(with_baseline=False).model_dump()
        p_req[key] = True
        with pytest.raises(ValidationError):
            FinalEvaluationRequest.model_validate(p_req)

    # Source contract module contains no banned runtime/IO/ML dependencies.
    contract_src = Path("contracts/final_evaluation.py").read_text(encoding="utf-8")
    tree = ast.parse(contract_src)
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module.split(".")[0])
    assert imported_modules.isdisjoint(
        {"os", "pathlib", "pickle", "joblib", "mlflow", "sqlite3", "urllib", "requests", "subprocess"}
    )


# ---------------------------------------------------------------------------
# Category O — Dedicated Final Gate Contract (O1-O8)
# ---------------------------------------------------------------------------


def test_category_o1_taxonomy_inventories_and_relations() -> None:
    gate_ids = get_args(FinalGateId)
    gate_codes = get_args(FinalGateFeedbackCode)
    private_codes = get_args(FinalFeedbackCode)
    public_codes = get_args(PublicFinalFeedbackCode)
    scope_vals = get_args(FinalEvaluationScope)

    assert scope_vals == ("FINAL",)
    assert len(gate_ids) == 22
    assert len(set(gate_ids)) == 22
    assert len(gate_codes) == 27
    assert len(set(gate_codes)) == 27
    assert len(private_codes) == 38
    assert len(set(private_codes)) == 38
    assert len(public_codes) == 4
    assert len(set(public_codes)) == 4

    assert set(gate_codes) <= set(private_codes)
    assert set(FINAL_GATE_FEEDBACK_COMPATIBILITY.keys()) == set(gate_ids)
    assert set().union(*FINAL_GATE_FEEDBACK_COMPATIBILITY.values()) == set(gate_codes)

    for forbidden_validation_code in (
        "INVALID_JUDGE_REQUEST",
        "CANDIDATE_NOT_SUCCESSFUL",
        "VALIDATION_NOT_AUTHORIZED",
        "ALL_REQUIRED_GATES_PASSED",
    ):
        assert forbidden_validation_code not in gate_codes
        assert forbidden_validation_code not in private_codes

    for terminal_code in public_codes:
        assert terminal_code not in gate_codes
        assert terminal_code in private_codes


@pytest.mark.parametrize(
    ("gate_id", "feedback_code", "expected_valid"),
    _ALL_GATE_COMPATIBILITY_PAIRS,
)
def test_category_o2_exhaustive_gate_code_compatibility(
    gate_id: str,
    feedback_code: str,
    expected_valid: bool,
) -> None:
    if expected_valid:
        gate_fail = _make_gate(
            gate_id=gate_id,
            outcome="FAIL",
            blocking=True,
            feedback_code=feedback_code,
        )
        gate_inc = _make_gate(
            gate_id=gate_id,
            outcome="INCONCLUSIVE",
            blocking=False,
            feedback_code=feedback_code,
        )
        assert gate_fail.feedback_code == feedback_code
        assert gate_inc.feedback_code == feedback_code
    else:
        with pytest.raises(ValidationError):
            _make_gate(
                gate_id=gate_id,
                outcome="FAIL",
                blocking=True,
                feedback_code=feedback_code,
            )


def test_category_o3_gate_outcomes_context_strict_bool_and_immutability() -> None:
    pass_gate = _make_gate(gate_id="G01_SCHEMA", outcome="PASS", blocking=True, feedback_code=None)
    na_gate = _make_gate(
        gate_id="F05_BASELINE_COMPARISON",
        outcome="NOT_APPLICABLE",
        blocking=False,
        feedback_code=None,
    )
    fail_gate = _make_gate(
        gate_id="G03_ARTIFACT",
        outcome="FAIL",
        blocking=True,
        feedback_code="ARTIFACT_INTEGRITY_FAILED",
    )
    inc_gate = _make_gate(
        gate_id="G12_LEAKAGE",
        outcome="INCONCLUSIVE",
        blocking=True,
        feedback_code="LEAKAGE_EVIDENCE_INCOMPLETE",
    )
    for gate in (pass_gate, na_gate, fail_gate, inc_gate):
        assert FinalGateResult.model_validate(gate.model_dump()) == gate
        assert FinalGateResult.model_validate_json(gate.model_dump_json()) == gate

    # Missing feedback on FAIL/INCONCLUSIVE and forbidden feedback on PASS/NOT_APPLICABLE.
    for outcome in ("FAIL", "INCONCLUSIVE"):
        with pytest.raises(ValidationError):
            _make_gate(gate_id="G03_ARTIFACT", outcome=outcome, blocking=True, feedback_code=None)
    for outcome in ("PASS", "NOT_APPLICABLE"):
        with pytest.raises(ValidationError):
            _make_gate(
                gate_id="G03_ARTIFACT",
                outcome=outcome,
                blocking=False,
                feedback_code="ARTIFACT_INTEGRITY_FAILED",
            )

    # Strict bool, duplicate context keys, corrupted context, extra field, immutability.
    for bad_bool in (1, 0, "true"):
        with pytest.raises(ValidationError):
            FinalGateResult(
                gate_id="G01_SCHEMA",
                outcome="PASS",
                blocking=bad_bool,  # type: ignore[arg-type]
            )
    with pytest.raises(ValidationError):
        FinalGateResult(
            gate_id="G01_SCHEMA",
            outcome="PASS",
            blocking=True,
            safe_context=(
                GateContextEntry(key="evidence_status", value="AVAILABLE"),
                GateContextEntry(key="evidence_status", value="VERIFIED"),
            ),
        )
    bad_ctx = GateContextEntry(key="evidence_status", value="AVAILABLE").model_construct(
        key="unexpected"
    )
    with pytest.raises(ValidationError):
        FinalGateResult(
            gate_id="G01_SCHEMA",
            outcome="PASS",
            blocking=True,
            safe_context=(bad_ctx,),
        )
    payload = pass_gate.model_dump()
    payload["auroc"] = 0.99
    with pytest.raises(ValidationError):
        FinalGateResult.model_validate(payload)
    with pytest.raises(ValidationError):
        pass_gate.outcome = "FAIL"  # type: ignore[misc]


def test_category_o4_final_gate_boundary_hardening_and_tuple_rules() -> None:
    valid_gate = _make_gate(
        gate_id="F04_PERFORMANCE",
        outcome="FAIL",
        blocking=True,
        feedback_code="PERFORMANCE_GATE_FAILED",
    )
    assert validate_final_gate_result(valid_gate) == valid_gate

    corrupt_copy = valid_gate.model_copy(update={"feedback_code": None})
    corrupt_construct = valid_gate.model_construct(
        gate_id="G05_ORIGIN",
        outcome="FAIL",
        blocking=True,
        feedback_code="PERFORMANCE_GATE_FAILED",
    )
    for bad in (corrupt_copy, corrupt_construct):
        with pytest.raises(ValidationError):
            validate_final_gate_result(bad)
        bad_priv = _make_private_record(
            execution_status="COMPLETED",
            verdict="FAIL",
            campaign_terminal_status="FINAL_REJECTED",
            gate_results=(valid_gate,),
            feedback_codes=("PERFORMANCE_GATE_FAILED", "FINAL_REJECTED"),
        ).model_copy(update={"gate_results": (bad,)})
        with pytest.raises(ValidationError):
            validate_private_final_evaluation_record(bad_priv)
        bad_init_priv = _make_private_record(
            initial=True,
            execution_status="COMPLETED",
            verdict="FAIL",
            campaign_terminal_status="FINAL_REJECTED",
            gate_results=(valid_gate,),
            feedback_codes=("PERFORMANCE_GATE_FAILED", "FINAL_REJECTED"),
        ).model_copy(update={"gate_results": (bad,)})
        with pytest.raises(ValidationError):
            validate_initial_campaign_private_final_evaluation_record(bad_init_priv)

    # Rejects validation GateResult both standalone and inside PrivateFinalEvaluationRecord.
    val_gate = GateResult(
        gate_id="G01_SCHEMA",
        outcome="FAIL",
        blocking=True,
        feedback_code="INVALID_JUDGE_REQUEST",
    )
    with pytest.raises(FinalEvaluationContractValidationError):
        validate_final_gate_result(val_gate)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        _make_private_record(
            execution_status="REJECTED",
            verdict="FAIL",
            campaign_terminal_status="FINAL_REJECTED",
            final_dataset_identity=None,
            champion_metrics_report_sha256=None,
            baseline_metrics_report_sha256=None,
            gate_results=(val_gate,),  # type: ignore[arg-type]
            feedback_codes=("FINAL_REJECTED",),
        )

    # Strict Python tuple vs JSON array normalization.
    py_dict = valid_gate.model_dump()
    py_dict["safe_context"] = list(py_dict["safe_context"])
    with pytest.raises(ValidationError):
        FinalGateResult.model_validate(py_dict)
    assert (
        FinalGateResult.model_validate_json(valid_gate.model_dump_json()) == valid_gate
    )


@pytest.mark.parametrize(
    ("emp_gate_id", "emp_code"),
    [
        ("F04_PERFORMANCE", "PERFORMANCE_GATE_FAILED"),
        ("F05_BASELINE_COMPARISON", "BASELINE_COMPARISON_FAILED"),
        ("F06_GENERALIZATION", "GENERALIZATION_GATE_FAILED"),
        ("F07_CALIBRATION", "CALIBRATION_GATE_FAILED"),
    ],
)
def test_category_o5_empirical_final_rejection_without_integrity_failure(
    emp_gate_id: str,
    emp_code: str,
) -> None:
    rec = _make_private_record(
        initial=True,
        with_baseline=True,
        execution_status="COMPLETED",
        verdict="FAIL",
        campaign_terminal_status="FINAL_REJECTED",
        gate_results=(
            _make_gate(gate_id="G01_SCHEMA", outcome="PASS", blocking=True),
            _make_gate(gate_id="G07_DATASET", outcome="PASS", blocking=True),
            _make_gate(gate_id="G12_LEAKAGE", outcome="PASS", blocking=True),
            _make_gate(
                gate_id=emp_gate_id,
                outcome="FAIL",
                blocking=True,
                feedback_code=emp_code,
            ),
        ),
        feedback_codes=(emp_code, "FINAL_REJECTED"),
    )
    pub = _make_public_result(
        execution_status="COMPLETED",
        verdict="FAIL",
        campaign_terminal_status="FINAL_REJECTED",
    )
    assert (
        validate_initial_campaign_private_public_final_result_binding(rec, pub) is None
    )
    assert pub.feedback_codes == ("FINAL_REJECTED",)
    assert emp_code not in pub.feedback_codes


def test_category_o6_pre_evaluation_and_baseline_comparison_restrictions() -> None:
    # REJECTED records must not contain any empirical gate F04..F07.
    for emp_gate_id, emp_code in (
        ("F04_PERFORMANCE", "PERFORMANCE_GATE_FAILED"),
        ("F05_BASELINE_COMPARISON", "BASELINE_COMPARISON_FAILED"),
        ("F06_GENERALIZATION", "GENERALIZATION_GATE_FAILED"),
        ("F07_CALIBRATION", "CALIBRATION_GATE_FAILED"),
    ):
        with pytest.raises(ValidationError):
            _make_private_record(
                execution_status="REJECTED",
                verdict="FAIL",
                campaign_terminal_status="FINAL_REJECTED",
                final_dataset_identity=None,
                champion_metrics_report_sha256=None,
                baseline_metrics_report_sha256=None,
                gate_results=(
                    _make_gate(
                        gate_id=emp_gate_id,
                        outcome="FAIL",
                        blocking=True,
                        feedback_code=emp_code,
                    ),
                ),
                feedback_codes=(emp_code, "FINAL_REJECTED"),
            )

    # COMPLETED F05_BASELINE_COMPARISON PASS/FAIL requires frozen_baseline & report sha.
    with pytest.raises(ValidationError):
        _make_private_record(
            with_baseline=False,
            execution_status="COMPLETED",
            verdict="PASS",
            campaign_terminal_status="FINAL_APPROVED",
            gate_results=(
                _make_gate(
                    gate_id="F05_BASELINE_COMPARISON", outcome="PASS", blocking=True
                ),
            ),
            feedback_codes=("FINAL_APPROVED",),
        )
    with pytest.raises(ValidationError):
        _make_private_record(
            with_baseline=False,
            execution_status="COMPLETED",
            verdict="FAIL",
            campaign_terminal_status="FINAL_REJECTED",
            gate_results=(
                _make_gate(
                    gate_id="F05_BASELINE_COMPARISON",
                    outcome="FAIL",
                    blocking=True,
                    feedback_code="BASELINE_COMPARISON_FAILED",
                ),
            ),
            feedback_codes=("BASELINE_COMPARISON_FAILED", "FINAL_REJECTED"),
        )


def test_category_o7_existing_validation_and_final_gate_contracts_isolated() -> None:
    # Existing GateResult still accepts its validation taxonomy.
    for val_code in (
        "INVALID_JUDGE_REQUEST",
        "CANDIDATE_NOT_SUCCESSFUL",
        "VALIDATION_NOT_AUTHORIZED",
    ):
        assert val_code in get_args(GateFeedbackCode)
        g = GateResult(
            gate_id="G01_SCHEMA", outcome="FAIL", blocking=True, feedback_code=val_code
        )
        assert g.feedback_code == val_code

    # Existing GateResult rejects final-only gate_ids and final-only feedback_codes.
    with pytest.raises(ValidationError):
        GateResult(gate_id="F04_PERFORMANCE", outcome="PASS", blocking=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        GateResult(
            gate_id="G01_SCHEMA",
            outcome="FAIL",
            blocking=True,
            feedback_code="INVALID_FINAL_REQUEST",  # type: ignore[arg-type]
        )

    # FinalGateResult rejects validation-only feedback codes.
    for val_code in (
        "INVALID_JUDGE_REQUEST",
        "CANDIDATE_NOT_SUCCESSFUL",
        "VALIDATION_NOT_AUTHORIZED",
        "ALL_REQUIRED_GATES_PASSED",
    ):
        with pytest.raises(ValidationError):
            _make_gate(
                gate_id="G01_SCHEMA",
                outcome="FAIL",
                blocking=True,
                feedback_code=val_code,
            )

    # PublicFinalEvaluationResult rejects nested FinalGateResult in Python and JSON.
    pub_payload = _make_public_result().model_dump()
    gate = _make_gate()
    pub_payload["gate_results"] = (gate,)
    with pytest.raises(ValidationError):
        PublicFinalEvaluationResult.model_validate(pub_payload)
    json_payload = json.loads(_make_public_result().model_dump_json())
    json_payload["gate_results"] = [json.loads(gate.model_dump_json())]
    with pytest.raises(ValidationError):
        PublicFinalEvaluationResult.model_validate_json(json.dumps(json_payload))


def test_category_o8_final_gate_governance_limitations_characterized() -> None:
    # A single F04_PERFORMANCE blocking PASS gate structurally satisfies FINAL_APPROVED
    # without proving policy completeness, real metric values, or approved thresholds.
    minimal_approved = _make_private_record(
        with_baseline=False,
        gate_results=(
            _make_gate(
                gate_id="F04_PERFORMANCE",
                outcome="PASS",
                blocking=True,
                feedback_code=None,
                evidence_reference="synthetic_unverified_ref",
            ),
        ),
        feedback_codes=("FINAL_APPROVED",),
    )
    assert validate_private_final_evaluation_record(minimal_approved) == minimal_approved
