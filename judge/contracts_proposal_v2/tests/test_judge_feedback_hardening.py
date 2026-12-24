"""Targeted regression hardening tests for provisional JudgeFeedback contracts (M3-DEV-007-H01).

All inputs are synthetic. Characterization tests document structural scope
boundaries rather than claiming production governance or policy enforcement.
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
from contracts.judge_request import InitialCampaignJudgeRequest, JudgeRequest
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


class FeedbackWrapper(StrictContract):
    feedback: JudgeFeedback


def make_ref(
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


def make_env(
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
        candidate_reference=make_ref(attempt=attempt, initial=initial, **ref_overrides),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        evaluation_dataset_identity=DIGEST_D,
        judge_policy_version=judge_policy_version,
        metrics_report_sha256=DIGEST_E,
    )


def make_req(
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
        candidate_reference=make_ref(attempt=attempt, initial=initial, **ref_overrides),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version=evaluation_protocol_version,
        authorization_id="auth-001",
    )


def pass_gate(
    gate_id: str = "G01_SCHEMA",
    blocking: bool = True,
    with_context: bool = True,
) -> GateResult:
    ctx = (GateContextEntry(key="check_status", value="VERIFIED"),) if with_context else ()
    return GateResult(
        gate_id=gate_id,
        outcome="PASS",
        blocking=blocking,
        safe_context=ctx,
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


def valid_pass_dict(
    attempt: int = 1,
    initial: bool = False,
    eligible: bool = True,
    with_context: bool = True,
    evaluation_id: str = "eval-001",
    evaluation_protocol_version: str = "proto-v1",
    judge_policy_version: str = "policy-v1",
    **ref_overrides,
) -> dict:
    return {
        "schema_version": "1.0.0",
        "evaluation_id": evaluation_id,
        "candidate_reference": make_ref(attempt=attempt, initial=initial, **ref_overrides),
        "evaluation_scope": "VALIDATION",
        "evaluation_protocol_version": evaluation_protocol_version,
        "judge_policy_version": judge_policy_version,
        "execution_status": "COMPLETED",
        "verdict": "PASS",
        "eligible_for_champion_selection": eligible,
        "metrics_envelope": make_env(
            attempt=attempt,
            initial=initial,
            evaluation_id=evaluation_id,
            evaluation_protocol_version=evaluation_protocol_version,
            judge_policy_version=judge_policy_version,
            **ref_overrides,
        ),
        "gate_results": (pass_gate("G01_SCHEMA", with_context=with_context),),
        "feedback_codes": ("ALL_REQUIRED_GATES_PASSED",),
        "audit_reference": "audit-001",
        "mlflow_run_id": "mlflow-run-001",
        "duration_seconds": 1.25,
    }


def valid_pass_json(attempt: int = 1, initial: bool = False, with_context: bool = True) -> str:
    cls = InitialCampaignJudgeFeedback if initial else JudgeFeedback
    return cls(**valid_pass_dict(attempt=attempt, initial=initial, with_context=with_context)).model_dump_json()


# ---------------------------------------------------------------------------
# Category A — JSON tuple reconstruction
# ---------------------------------------------------------------------------


def test_cat_a_general_and_initial_json_round_trip_preserves_tuples_and_immutability():
    gen_fb = JudgeFeedback(**valid_pass_dict(attempt=3, initial=False))
    gen_rt = JudgeFeedback.model_validate_json(gen_fb.model_dump_json())

    assert isinstance(gen_rt, JudgeFeedback)
    assert isinstance(gen_rt.feedback_codes, tuple)
    assert isinstance(gen_rt.gate_results, tuple)
    assert isinstance(gen_rt.gate_results[0], GateResult)
    assert isinstance(gen_rt.gate_results[0].safe_context, tuple)
    assert isinstance(gen_rt.gate_results[0].safe_context[0], GateContextEntry)
    assert gen_rt.candidate_reference.identity.attempt == 3

    init_fb = InitialCampaignJudgeFeedback(**valid_pass_dict(attempt=2, initial=True))
    init_rt = InitialCampaignJudgeFeedback.model_validate_json(init_fb.model_dump_json())

    assert isinstance(init_rt, InitialCampaignJudgeFeedback)
    assert isinstance(init_rt.candidate_reference, InitialCampaignArtifactReference)
    assert isinstance(init_rt.candidate_reference.identity, InitialCampaignExecutionIdentity)
    assert isinstance(init_rt.metrics_envelope, InitialCampaignJudgeMetricsEnvelope)
    assert isinstance(init_rt.feedback_codes, tuple)
    assert isinstance(init_rt.gate_results, tuple)
    assert isinstance(init_rt.gate_results[0].safe_context, tuple)

    with pytest.raises(ValidationError):
        init_rt.verdict = "FAIL"
    with pytest.raises(AttributeError):
        init_rt.feedback_codes.append("TRACKING_FAILED")  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        init_rt.gate_results[0].safe_context.append(  # type: ignore[attr-defined]
            GateContextEntry(key="evidence_status", value="AVAILABLE")
        )


def test_cat_a_empty_safe_context_and_empty_gate_results_json_round_trip():
    empty_ctx_rt = JudgeFeedback.model_validate_json(valid_pass_json(attempt=1, with_context=False))
    assert isinstance(empty_ctx_rt.gate_results, tuple)
    assert isinstance(empty_ctx_rt.gate_results[0].safe_context, tuple)
    assert empty_ctx_rt.gate_results[0].safe_context == ()

    failed_fb = JudgeFeedback(
        evaluation_id="eval-empty-gates",
        candidate_reference=make_ref(attempt=1),
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        judge_policy_version="policy-v1",
        execution_status="FAILED",
        verdict="INCONCLUSIVE",
        eligible_for_champion_selection=False,
        metrics_envelope=None,
        gate_results=(),
        feedback_codes=("EVALUATION_FAILED",),
        audit_reference="audit-empty-gates",
    )
    failed_rt = JudgeFeedback.model_validate_json(failed_fb.model_dump_json())
    assert isinstance(failed_rt.gate_results, tuple)
    assert isinstance(failed_rt.feedback_codes, tuple)
    assert failed_rt.gate_results == ()


# ---------------------------------------------------------------------------
# Category B — Strict Python-mode collection enforcement
# ---------------------------------------------------------------------------


def test_cat_b_python_mode_rejects_lists_dicts_strings_and_invalid_members():
    # Python list for feedback_codes
    p_codes_list = valid_pass_dict()
    p_codes_list["feedback_codes"] = ["ALL_REQUIRED_GATES_PASSED"]
    with pytest.raises(ValidationError) as exc_codes:
        JudgeFeedback(**p_codes_list)
    assert exc_codes.value.errors()[0]["loc"] == ("feedback_codes",)
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(p_codes_list)

    # Python list for gate_results
    p_gates_list = valid_pass_dict()
    p_gates_list["gate_results"] = [pass_gate("G01_SCHEMA")]
    with pytest.raises(ValidationError) as exc_gates:
        JudgeFeedback(**p_gates_list)
    assert exc_gates.value.errors()[0]["loc"] == ("gate_results",)
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(p_gates_list)

    # Python list for nested safe_context inside GateResult and JudgeFeedback
    with pytest.raises(ValidationError) as exc_ctx:
        GateResult(
            gate_id="G01_SCHEMA",
            outcome="PASS",
            blocking=True,
            safe_context=[GateContextEntry(key="check_status", value="VERIFIED")],  # type: ignore[arg-type]
        )
    assert exc_ctx.value.errors()[0]["loc"] == ("safe_context",)

    p_nested_ctx_list = valid_pass_dict()
    p_nested_ctx_list["gate_results"] = (
        {
            "gate_id": "G01_SCHEMA",
            "outcome": "PASS",
            "blocking": True,
            "safe_context": [{"key": "check_status", "value": "VERIFIED"}],
        },
    )
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(p_nested_ctx_list)

    # Dict and string instead of tuple on feedback_codes and gate_results
    for bad_collection in ({"a": 1}, "ALL_REQUIRED_GATES_PASSED"):
        p_bad_fc = valid_pass_dict()
        p_bad_fc["feedback_codes"] = bad_collection
        with pytest.raises(ValidationError):
            JudgeFeedback(**p_bad_fc)

        p_bad_gr = valid_pass_dict()
        p_bad_gr["gate_results"] = bad_collection
        with pytest.raises(ValidationError):
            JudgeFeedback(**p_bad_gr)

    # Invalid tuple members
    p_bad_fc_member = valid_pass_dict()
    p_bad_fc_member["feedback_codes"] = (123,)
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_bad_fc_member)

    p_bad_gr_member = valid_pass_dict()
    p_bad_gr_member["gate_results"] = ("not-a-gate",)
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_bad_gr_member)


# ---------------------------------------------------------------------------
# Category C — Adversarial JSON reconstruction
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mutator", "expected_loc_prefix"),
    [
        (lambda d: d["gate_results"][0].__setitem__("gate_id", "G99_UNKNOWN"), ("gate_results",)),
        (lambda d: d["gate_results"][0].__setitem__("outcome", "UNKNOWN_OUTCOME"), ("gate_results",)),
        (lambda d: d["gate_results"][0].__setitem__("blocking", 1), ("gate_results",)),
        (lambda d: d["gate_results"][0].__setitem__("blocking", "true"), ("gate_results",)),
        (lambda d: d["gate_results"][0].__setitem__("feedback_code", "UNKNOWN_GATE_CODE"), ("gate_results",)),
        (lambda d: d["gate_results"][0]["safe_context"][0].__setitem__("key", "bad_key"), ("gate_results",)),
        (lambda d: d["gate_results"][0]["safe_context"][0].__setitem__("value", "bad_value"), ("gate_results",)),
        (lambda d: d["gate_results"][0].__setitem__("safe_context", ["malformed-entry"]), ("gate_results",)),
        (
            lambda d: d["gate_results"][0]["safe_context"].append(
                {"key": "check_status", "value": "MATCHED"}
            ),
            ("gate_results",),
        ),
        (lambda d: d.__setitem__("unknown_top_level", True), ("unknown_top_level",)),
        (lambda d: d["gate_results"][0].__setitem__("unknown_gate_field", True), ("gate_results",)),
        (lambda d: d["gate_results"][0]["safe_context"][0].__setitem__("unknown_ctx_field", True), ("gate_results",)),
        (lambda d: d["candidate_reference"].__setitem__("unknown_ref_field", True), ("candidate_reference",)),
        (lambda d: d["candidate_reference"]["identity"].__setitem__("unknown_id_field", True), ("candidate_reference",)),
        (lambda d: d["metrics_envelope"].__setitem__("unknown_env_field", True), ("metrics_envelope",)),
        (lambda d: d.__setitem__("feedback_codes", ["UNKNOWN_FEEDBACK_CODE"]), ("feedback_codes",)),
        (
            lambda d: d.__setitem__(
                "feedback_codes",
                ["ALL_REQUIRED_GATES_PASSED", "ALL_REQUIRED_GATES_PASSED"],
            ),
            (),
        ),
        (
            lambda d: d["gate_results"].append(
                {
                    "gate_id": "G01_SCHEMA",
                    "outcome": "PASS",
                    "blocking": True,
                    "feedback_code": None,
                    "safe_context": [],
                    "evidence_reference": "ev-001",
                }
            ),
            (),
        ),
        (lambda d: d.__setitem__("feedback_codes", {"bad": "dict"}), ("feedback_codes",)),
        (lambda d: d.__setitem__("gate_results", "not-an-array"), ("gate_results",)),
        (lambda d: d["gate_results"][0].__setitem__("safe_context", {"bad": "dict"}), ("gate_results",)),
    ],
)
def test_cat_c_adversarial_json_reconstruction_rejects_single_field_mutations(mutator, expected_loc_prefix):
    raw_dict = json.loads(valid_pass_json(attempt=1, initial=False))
    mutator(raw_dict)

    with pytest.raises(ValidationError) as exc_info:
        JudgeFeedback.model_validate_json(json.dumps(raw_dict))

    if expected_loc_prefix:
        assert any(err["loc"][: len(expected_loc_prefix)] == expected_loc_prefix for err in exc_info.value.errors())


# ---------------------------------------------------------------------------
# Category D — Initial campaign JSON enforcement
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("attempt", [1, 2])
def test_cat_d_initial_campaign_json_accepts_attempts_1_and_2(attempt):
    payload_json = valid_pass_json(attempt=attempt, initial=False)
    rehydrated = InitialCampaignJudgeFeedback.model_validate_json(payload_json)
    validated = validate_initial_campaign_judge_feedback(rehydrated)

    assert isinstance(validated, InitialCampaignJudgeFeedback)
    assert validated.candidate_reference.identity.attempt == attempt


@pytest.mark.parametrize("attempt", [3, 10000])
def test_cat_d_initial_campaign_json_rejects_attempts_3_and_10000_while_general_accepts(attempt):
    gen_json = valid_pass_json(attempt=attempt, initial=False)

    gen_rt = JudgeFeedback.model_validate_json(gen_json)
    assert gen_rt.candidate_reference.identity.attempt == attempt

    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedback.model_validate_json(gen_json)

    with pytest.raises(ValidationError):
        validate_initial_campaign_judge_feedback(gen_rt)


@pytest.mark.parametrize("bad_attempt", [True, "1", 1.5])
def test_cat_d_json_rejects_boolean_string_and_fractional_attempts(bad_attempt):
    raw_dict = json.loads(valid_pass_json(attempt=1, initial=True))
    raw_dict["candidate_reference"]["identity"]["attempt"] = bad_attempt
    raw_dict["metrics_envelope"]["candidate_reference"]["identity"]["attempt"] = bad_attempt

    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedback.model_validate_json(json.dumps(raw_dict))


def test_cat_d_json_rejects_invalid_nested_artifact_and_metrics_envelope_attempts():
    raw_dict = json.loads(valid_pass_json(attempt=1, initial=True))
    raw_dict["candidate_reference"]["identity"]["attempt"] = 3
    raw_dict["candidate_reference"]["artifact_uri"] = "campaign-001/experiment-001/attempt_003/pipeline.joblib"
    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedback.model_validate_json(json.dumps(raw_dict))

    raw_dict_env = json.loads(valid_pass_json(attempt=1, initial=True))
    raw_dict_env["metrics_envelope"]["candidate_reference"]["identity"]["attempt"] = 10000
    raw_dict_env["metrics_envelope"]["candidate_reference"]["artifact_uri"] = (
        "campaign-001/experiment-001/attempt_10000/pipeline.joblib"
    )
    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedback.model_validate_json(json.dumps(raw_dict_env))


# ---------------------------------------------------------------------------
# Category E — Corrupted nested object protection
# ---------------------------------------------------------------------------


def test_cat_e_corrupted_nested_objects_rejected_across_boundaries():
    bad_gen_ref = make_ref(attempt=3, initial=False)
    bad_init_env = InitialCampaignJudgeMetricsEnvelope.model_construct(
        schema_version="1.0.0",
        evaluation_id="eval-001",
        candidate_reference=bad_gen_ref,
        evaluation_scope="VALIDATION",
        evaluation_protocol_version="proto-v1",
        evaluation_dataset_identity=DIGEST_D,
        judge_policy_version="policy-v1",
        metrics_report_sha256=DIGEST_E,
    )

    # 1. Corrupted InitialCampaignJudgeMetricsEnvelope nested inside general JudgeFeedback
    p_env_in_gen = valid_pass_dict(attempt=3, initial=False)
    p_env_in_gen["metrics_envelope"] = bad_init_env
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_env_in_gen)

    # 2. Corrupted InitialCampaignJudgeMetricsEnvelope nested inside InitialCampaignJudgeFeedback
    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedback(**p_env_in_gen)

    # 3 & 4. Corrupted CandidateExecutionIdentity & InitialCampaignExecutionIdentity
    bad_gen_ident = CandidateExecutionIdentity.model_construct(
        campaign_id="con",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=0,
    )
    bad_ref_from_gen_ident = CandidateArtifactReference.model_construct(
        identity=bad_gen_ident,
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_001/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    p_bad_ident = valid_pass_dict(attempt=1)
    p_bad_ident["candidate_reference"] = bad_ref_from_gen_ident
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_bad_ident)

    bad_init_ident = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="campaign-001",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=3,
    )
    bad_ref_from_init_ident = InitialCampaignArtifactReference.model_construct(
        identity=bad_init_ident,
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_003/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    p_bad_init_ident = valid_pass_dict(attempt=3, initial=False)
    p_bad_init_ident["candidate_reference"] = bad_ref_from_init_ident
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_bad_init_ident)

    # 5 & 6. Corrupted CandidateArtifactReference & InitialCampaignArtifactReference
    corrupted_gen_ref = make_ref(attempt=1, initial=False).model_copy(
        update={"artifact_uri": "../escape/pipeline.joblib"}
    )
    p_corrupted_gen_ref = valid_pass_dict(attempt=1)
    p_corrupted_gen_ref["candidate_reference"] = corrupted_gen_ref
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_corrupted_gen_ref)

    corrupted_init_ref = InitialCampaignArtifactReference.model_construct(
        identity=make_ref(attempt=3, initial=False).identity,
        artifact_id="artifact-001",
        artifact_uri="campaign-001/experiment-001/attempt_003/pipeline.joblib",
        artifact_sha256=DIGEST_A,
        provenance_sha256=DIGEST_B,
        split_manifest_id=DIGEST_C,
    )
    p_corrupted_init_ref = valid_pass_dict(attempt=3, initial=False)
    p_corrupted_init_ref["candidate_reference"] = corrupted_init_ref
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_corrupted_init_ref)

    # 7 & 8. Corrupted GateResult & GateContextEntry
    bad_ctx = GateContextEntry.model_construct(key="invalid_key", value="invalid_val")
    bad_gate = GateResult.model_construct(
        gate_id="G01_SCHEMA",
        outcome="PASS",
        blocking=True,
        safe_context=(bad_ctx,),
    )
    p_bad_gate = valid_pass_dict()
    p_bad_gate["gate_results"] = (bad_gate,)
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_bad_gate)

    # 9. Corrupted general feedback converted to initial campaign feedback
    corrupted_gen_fb = JudgeFeedback(**valid_pass_dict(attempt=1)).model_copy(
        update={"verdict": "FAIL"}
    )
    with pytest.raises(ValidationError):
        InitialCampaignJudgeFeedback.model_validate(corrupted_gen_fb)
    with pytest.raises(ValidationError):
        validate_initial_campaign_judge_feedback(corrupted_gen_fb)

    # 10. Corrupted specialized feedback crossing general feedback boundary (no widening)
    corrupted_init_fb = InitialCampaignJudgeFeedback.model_construct(
        **valid_pass_dict(attempt=3, initial=False)
    )
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(corrupted_init_fb)
    with pytest.raises(ValidationError):
        FeedbackWrapper(feedback=corrupted_init_fb)
    with pytest.raises(ValidationError):
        validate_judge_feedback(corrupted_init_fb)

    deep_corrupted_init_fb = InitialCampaignJudgeFeedback.model_construct(
        **{
            **valid_pass_dict(attempt=3, initial=False),
            "candidate_reference": bad_ref_from_init_ident,
            "metrics_envelope": bad_init_env,
        }
    )
    with pytest.raises(ValidationError):
        JudgeFeedback.model_validate(deep_corrupted_init_fb)
    with pytest.raises(ValidationError):
        FeedbackWrapper(feedback=deep_corrupted_init_fb)
    with pytest.raises(ValidationError):
        validate_judge_feedback(deep_corrupted_init_fb)


# ---------------------------------------------------------------------------
# Category F — Decision consistency isolation
# ---------------------------------------------------------------------------


def test_cat_f_pass_isolation_and_nonblocking_failure_cases():
    # PASS without metrics
    p_no_metrics = valid_pass_dict()
    p_no_metrics["metrics_envelope"] = None
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_no_metrics)

    # PASS without gates
    p_no_gates = valid_pass_dict()
    p_no_gates["gate_results"] = ()
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_no_gates)

    # PASS without aggregate success code
    p_no_agg = valid_pass_dict()
    p_no_agg["feedback_codes"] = ("TRACKING_FAILED",)
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_no_agg)

    # PASS with contradictory feedback codes
    p_contra = valid_pass_dict()
    p_contra["feedback_codes"] = ("ALL_REQUIRED_GATES_PASSED", "PERFORMANCE_GATE_FAILED")
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_contra)

    # PASS with no blocking PASS gate (only non-blocking PASS gate)
    p_no_blocking_pass = valid_pass_dict()
    p_no_blocking_pass["gate_results"] = (pass_gate("G01_SCHEMA", blocking=False),)
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_no_blocking_pass)

    # PASS with blocking FAIL (overlaps with sole-success-code rule because fail_gate carries a code)
    p_blocking_fail = valid_pass_dict()
    p_blocking_fail["gate_results"] = (pass_gate("G01_SCHEMA"), fail_gate("G03_ARTIFACT", blocking=True))
    p_blocking_fail["feedback_codes"] = ("ALL_REQUIRED_GATES_PASSED", "ARTIFACT_INTEGRITY_FAILED")
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_blocking_fail)

    # PASS with blocking INCONCLUSIVE (overlaps with sole-success-code rule)
    p_blocking_inc = valid_pass_dict()
    p_blocking_inc["gate_results"] = (pass_gate("G01_SCHEMA"), inconclusive_gate("G04_PROVENANCE", blocking=True))
    p_blocking_inc["feedback_codes"] = ("ALL_REQUIRED_GATES_PASSED", "PROVENANCE_INCOMPLETE")
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_blocking_inc)

    # PASS containing an actual nonblocking FAIL gate carrying a failure code
    p_nonblocking_fail = valid_pass_dict()
    p_nonblocking_fail["gate_results"] = (
        pass_gate("G01_SCHEMA", blocking=True),
        fail_gate("G03_ARTIFACT", blocking=False, feedback_code="ARTIFACT_INTEGRITY_FAILED"),
    )
    p_nonblocking_fail["feedback_codes"] = ("ALL_REQUIRED_GATES_PASSED", "ARTIFACT_INTEGRITY_FAILED")
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_nonblocking_fail)

    # PASS containing an actual nonblocking INCONCLUSIVE gate carrying a feedback code
    p_nonblocking_inc = valid_pass_dict()
    p_nonblocking_inc["gate_results"] = (
        pass_gate("G01_SCHEMA", blocking=True),
        inconclusive_gate("G04_PROVENANCE", blocking=False, feedback_code="PROVENANCE_INCOMPLETE"),
    )
    p_nonblocking_inc["feedback_codes"] = ("ALL_REQUIRED_GATES_PASSED", "PROVENANCE_INCOMPLETE")
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_nonblocking_inc)

    # PASS with champion eligibility disabled remains valid
    p_disabled_elig = JudgeFeedback(**valid_pass_dict(eligible=False))
    assert p_disabled_elig.verdict == "PASS"
    assert p_disabled_elig.eligible_for_champion_selection is False


def test_cat_f_fail_inconclusive_rejected_and_failed_isolation():
    # FAIL without a blocking FAIL gate
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-f1",
            candidate_reference=make_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="COMPLETED",
            verdict="FAIL",
            eligible_for_champion_selection=False,
            gate_results=(fail_gate("G03_ARTIFACT", blocking=False),),
            feedback_codes=("ARTIFACT_INTEGRITY_FAILED",),
            audit_reference="audit-f1",
        )

    # INCONCLUSIVE hiding a blocking FAIL gate
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-f2",
            candidate_reference=make_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="COMPLETED",
            verdict="INCONCLUSIVE",
            eligible_for_champion_selection=False,
            gate_results=(fail_gate("G03_ARTIFACT", blocking=True),),
            feedback_codes=("ARTIFACT_INTEGRITY_FAILED",),
            audit_reference="audit-f2",
        )

    # REJECTED containing metrics (gate code and aggregate code agree)
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-f3",
            candidate_reference=make_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="REJECTED",
            verdict="FAIL",
            eligible_for_champion_selection=False,
            metrics_envelope=make_env(),
            gate_results=(fail_gate("G11_AUTHORIZATION", blocking=True, feedback_code="VALIDATION_NOT_AUTHORIZED"),),
            feedback_codes=("VALIDATION_NOT_AUTHORIZED",),
            audit_reference="audit-f3",
        )

    # REJECTED with champion eligibility enabled
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-f4",
            candidate_reference=make_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="REJECTED",
            verdict="FAIL",
            eligible_for_champion_selection=True,
            metrics_envelope=None,
            gate_results=(fail_gate("G11_AUTHORIZATION", blocking=True, feedback_code="VALIDATION_NOT_AUTHORIZED"),),
            feedback_codes=("VALIDATION_NOT_AUTHORIZED",),
            audit_reference="audit-f4",
        )

    # FAILED with champion eligibility enabled
    with pytest.raises(ValidationError):
        JudgeFeedback(
            evaluation_id="eval-f5",
            candidate_reference=make_ref(),
            evaluation_scope="VALIDATION",
            evaluation_protocol_version="proto-v1",
            judge_policy_version="policy-v1",
            execution_status="FAILED",
            verdict="INCONCLUSIVE",
            eligible_for_champion_selection=True,
            metrics_envelope=None,
            gate_results=(),
            feedback_codes=("EVALUATION_FAILED",),
            audit_reference="audit-f5",
        )

    # FAILED with PASS
    p_failed_pass = valid_pass_dict()
    p_failed_pass["execution_status"] = "FAILED"
    p_failed_pass["eligible_for_champion_selection"] = False
    with pytest.raises(ValidationError):
        JudgeFeedback(**p_failed_pass)


# ---------------------------------------------------------------------------
# Category G — Binding boundary regression
# ---------------------------------------------------------------------------


def test_cat_g_binding_boundaries_and_static_error_messages():
    req = make_req(attempt=1, initial=False)
    fb = JudgeFeedback(**valid_pass_dict(attempt=1, initial=False))
    validate_request_feedback_binding(req, fb)

    # Mismatch between individually valid request and feedback (static error without raw IDs/digests)
    mismatched_req = make_req(attempt=1, initial=False, artifact_sha256=DIGEST_ALT)
    with pytest.raises(JudgeFeedbackValidationError) as exc_bind:
        validate_request_feedback_binding(mismatched_req, fb)
    assert DIGEST_ALT not in str(exc_bind.value)
    assert DIGEST_A not in str(exc_bind.value)

    # Mismatch between individually valid feedback and metrics_envelope (feedback-to-metrics binding)
    mismatched_env = make_env(attempt=1, initial=False, judge_policy_version="policy-v99")
    fb_mismatched_env = fb.model_copy(update={"metrics_envelope": mismatched_env})
    with pytest.raises(ValidationError) as exc_fb_env:
        validate_judge_feedback(fb_mismatched_env)
    assert "policy-v99" not in str(exc_fb_env.value.errors()[0]["msg"])

    # Request-to-metrics binding mismatch invoked through feedback boundary
    with pytest.raises(ValidationError):
        validate_request_feedback_binding(req, fb_mismatched_env)

    # Corrupted nested metrics envelope caught when invoked through request-feedback binding
    corrupted_env = make_env(attempt=1, initial=False).model_copy(
        update={"evaluation_dataset_identity": "not-a-sha256"}
    )
    fb_corrupted_env = fb.model_copy(update={"metrics_envelope": corrupted_env})
    with pytest.raises(ValidationError):
        validate_request_feedback_binding(req, fb_corrupted_env)

    # Attempt 10000 rejected under initial campaign binding on both inputs
    req_10000 = make_req(attempt=10000, initial=False)
    fb_10000 = JudgeFeedback(**valid_pass_dict(attempt=10000, initial=False))
    with pytest.raises(ValidationError):
        validate_initial_campaign_request_feedback_binding(req_10000, fb_10000)

    req_1 = make_req(attempt=1, initial=True)
    with pytest.raises(ValidationError):
        validate_initial_campaign_request_feedback_binding(req_1, fb_10000)

    # Non-model inputs rejected with static messages
    with pytest.raises(JudgeFeedbackValidationError):
        validate_request_feedback_binding({}, fb)  # type: ignore[arg-type]
    with pytest.raises(JudgeFeedbackValidationError):
        validate_initial_campaign_request_feedback_binding(req_1, {})  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Category H — Governance characterization
# ---------------------------------------------------------------------------


def test_cat_h_governance_characterization():
    """Characterization: schema validation does not establish runtime governance or authorization."""
    # Single non-authoritative blocking gate PASS does not prove completeness or trusted policy.
    fb = validate_initial_campaign_judge_feedback(
        JudgeFeedback(**valid_pass_dict(attempt=1, initial=True, eligible=True))
    )
    assert fb.verdict == "PASS"
    assert fb.eligible_for_champion_selection is True
    assert fb.evaluation_scope == "VALIDATION"
    assert not hasattr(fb, "optimization_closed")
    assert not hasattr(fb, "release_authorized")
    assert not hasattr(fb, "allow_final_test")

    # Serializing private feedback does not authorize disclosure; digest syntax does not check bytes.
    serialized = fb.model_dump_json()
    assert "audit-001" in serialized
    assert fb.metrics_envelope is not None
    assert fb.metrics_envelope.metrics_report_sha256 == DIGEST_E
