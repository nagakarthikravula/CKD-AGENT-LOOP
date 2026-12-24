"""M1-A15 Workstreams A15.2 & A15.3: P8-R02 provenance & P8-R03 sentinel error sanitization (0 fits)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from ml.cross_validation import build_grouped_cv_splits
from ml.data_errors import DataPipelineError
from ml.dataset_fingerprint import ORDERED_V2_PREDICTORS as V2_PREDS, compute_canonical_digest_from_frames
from ml.research_dataset import (
    SYNTHETIC_TEST_PROVENANCE_MODE,
    ResearchDatasetContext,
    verify_trusted_synthetic_context_provenance,
)
from ml.training_pipeline import build_synthetic_research_fixture_context
from ml.training_validation import (
    APPROVED_M1_A15_NO_FIT_AUTH_REFERENCE,
    TRAINING_AUTHORIZATION_MODE_SYNTHETIC_NONFITTING,
    ResearchTrainingExecutionContext,
    ResearchTrainingRequest,
    TrainingErrorCode,
    TrainingPipelineError,
    validate_synthetic_dataset_and_splits,
    validate_training_authorization,
    validate_training_request,
)
from scripts.verify_phase8_synthetic_training import run_cli as run_p8_cli

# Deliberately constructed synthetic test sentinels (Section 30)
TEST_SENTINELS: tuple[str, ...] = (
    r"C:\Users\secret_admin\private_ckd\real_train.csv",
    "SENSITIVE-PAT-778899",
    "SENSITIVE-LM-998877",
    "sk-fake-secret-token-999111",
    "APIKEY_SUPER_SECRET_42",
    "bad_mode_XYZ_SECRET",
    "evil_param_PAYLOAD",
    "NestedTracebackMarkerLine2",
)


def _scan_serialized_for_sentinels(text: str) -> list[str]:
    return [s for s in TEST_SENTINELS if s in text]


def test_p8_r02_genuine_versus_manual_and_tampered_synthetic_contexts(tmp_path: Path) -> None:
    syn_ctx, _ = build_synthetic_research_fixture_context(tmp_path, num_patients=20)
    assert verify_trusted_synthetic_context_provenance(syn_ctx)["trusted_loader_origin_verified"] is True

    # 1. Manually constructed ResearchDatasetContext with dataset_verified=True, copied report, & valid fingerprint
    recomputed_fp = compute_canonical_digest_from_frames(
        X=syn_ctx.X,
        y=syn_ctx.y,
        groups=syn_ctx.groups,
        metadata=syn_ctx.metadata,
        dataset_version=syn_ctx.dataset_version,
        feature_schema_version=syn_ctx.feature_schema_version,
        target_schema_identity=syn_ctx.target_schema_identity,
        feature_bundle=syn_ctx.feature_bundle,
        ordered_predictors=syn_ctx.ordered_feature_names,
        partition_identity=syn_ctx.partition_identity,
    )
    manual_ctx = ResearchDatasetContext(
        dataset_version=syn_ctx.dataset_version,
        feature_schema_version=syn_ctx.feature_schema_version,
        target_schema_identity=syn_ctx.target_schema_identity,
        feature_bundle=syn_ctx.feature_bundle,
        ordered_feature_names=syn_ctx.ordered_feature_names,
        raw_source_sha256=syn_ctx.raw_source_sha256,
        raw_source_size_bytes=syn_ctx.raw_source_size_bytes,
        canonical_dataset_fingerprint=recomputed_fp,
        fingerprint_protocol_version=syn_ctx.fingerprint_protocol_version,
        row_ordering_policy=syn_ctx.row_ordering_policy,
        partition_identity=syn_ctx.partition_identity,
        row_count=syn_ctx.row_count,
        patient_count=syn_ctx.patient_count,
        provenance_mode=SYNTHETIC_TEST_PROVENANCE_MODE,
        dataset_scope=syn_ctx.dataset_scope,
        authorization_reference="FORGED_MANUAL_AUTH",
        validation_report=copy.deepcopy(syn_ctx.validation_report),
        _X=syn_ctx.X,
        _y=syn_ctx.y,
        _groups=syn_ctx.groups,
        _metadata=syn_ctx.metadata,
        dataset_verified=True,
    )
    # Content integrity passes on verify_integrity(), BUT trusted loader provenance check REJECTS manual construction
    manual_ctx.verify_integrity()
    with pytest.raises(DataPipelineError):
        verify_trusted_synthetic_context_provenance(manual_ctx)
    with pytest.raises(TrainingPipelineError) as exc_manual:
        validate_synthetic_dataset_and_splits(manual_ctx, expected_dataset_fingerprint=recomputed_fp)
    assert exc_manual.value.code == TrainingErrorCode.DATASET_PROVENANCE_MISMATCH

    # 2. Tampering features, targets, groups, metadata, or provenance on shallow copy fails before split/fit
    for attr_name, bad_val in [
        ("_X", syn_ctx.X.assign(age_years=syn_ctx.X["age_years"] + 1.0)),
        ("_y", 1 - syn_ctx.y),
        ("_groups", syn_ctx.groups.astype(str) + "_MUT"),
        ("_X", syn_ctx.X[list(reversed(V2_PREDS))]),
        ("provenance_mode", "LOCAL_SUPERVISED_RESEARCH_ONLY"),
    ]:
        mut = copy.copy(syn_ctx)
        object.__setattr__(mut, attr_name, bad_val)
        with pytest.raises(TrainingPipelineError) as exc_mut:
            validate_synthetic_dataset_and_splits(mut, expected_dataset_fingerprint=syn_ctx.canonical_dataset_fingerprint)
        assert exc_mut.value.code == TrainingErrorCode.DATASET_PROVENANCE_MISMATCH


def test_p8_r03_sentinel_scanner_positive_control_and_zero_leakage(tmp_path: Path) -> None:
    # Positive control: scanner MUST detect sentinel when intentionally leaked into a disposable dict
    intentional_leak = json.dumps({"error": "debug sk-fake-secret-token-999111 leaked"})
    assert _scan_serialized_for_sentinels(intentional_leak) == ["sk-fake-secret-token-999111"]

    # Negative injection paths across ALL error categories: NO sentinel may escape into str(exc), to_dict(), or CLI output
    outputs_to_scan: list[str] = []

    def _capture(exc: TrainingPipelineError) -> None:
        outputs_to_scan.append(str(exc))
        outputs_to_scan.append(json.dumps(exc.to_dict()))

    # 1. Invalid execution mode, raw path, and token sentinel
    for s_val in TEST_SENTINELS:
        with pytest.raises(TrainingPipelineError) as e1:
            validate_training_authorization(
                ResearchTrainingExecutionContext(
                    mode=s_val,
                    authorized=True,
                    authorization_reference=s_val,
                )
            )
        _capture(e1.value)

    # 2. Invalid model identifier, invalid param, unsupported policy with sentinel values
    with pytest.raises(TrainingPipelineError) as e2:
        validate_training_request(
            ResearchTrainingRequest(
                campaign_id="SENSITIVE-PAT-778899",
                trial_id="APIKEY_SUPER_SECRET_42",
                model_type="bad_mode_XYZ_SECRET",
                hyperparameters={"evil_param_PAYLOAD": "sk-fake-secret-token-999111"},
                weighting_policy="sk-fake-secret-token-999111",
                dataset_fingerprint="a" * 64,
            )
        )
    _capture(e2.value)

    # 3. Direct safe_context injection of untrusted keys/values & multiline nested exception
    nested = TrainingPipelineError(
        TrainingErrorCode.DATASET_PROVENANCE_MISMATCH,
        "Internal C:\\Users\\secret_admin\\private_ckd\\real_train.csv\nNestedTracebackMarkerLine2",
        stage="bad_mode_XYZ_SECRET",
        safe_context={
            "mode": "bad_mode_XYZ_SECRET",
            "model_type": "SENSITIVE-LM-998877",
            "parameter_name": "evil_param_PAYLOAD",
            "policy": "APIKEY_SUPER_SECRET_42",
            "access_state": r"C:\Users\secret_admin\private_ckd\real_train.csv",
            "secret_key": "sk-fake-secret-token-999111",
            "campaign_id": "SENSITIVE-PAT-778899",
        },
    )
    _capture(nested)

    # 4. CLI invalid auth path with sentinel token
    rc, cli_payload = run_p8_cli(
        [
            "--mode",
            "synthetic-nonfitting-validation",
            "--authorize-synthetic",
            "--authorization-reference",
            "sk-fake-secret-token-999111",
        ]
    )
    assert rc == 1
    outputs_to_scan.append(json.dumps(cli_payload))

    for out in outputs_to_scan:
        leaked = _scan_serialized_for_sentinels(out)
        assert leaked == [], f"Sentinels leaked in public error boundary: {leaked}"
