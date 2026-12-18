"""Phase 4.1 regression tests for M1-P4-005: DatasetContext integrity & invariant enforcement."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from ml.config import EXPECTED_RAW_TRAIN_SHA256
from ml.data_context import DatasetContext, DatasetValidationReport
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.dataset_fingerprint import compute_canonical_digest_from_frames
from tests.phase4_fixtures import build_synthetic_rows, load_synthetic_from_rows


def test_m1_p4_005_static_token_removed_and_all_invariants_enforced(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=2)
    _, valid_ctx = load_synthetic_from_rows(tmp_path, header, rows)

    # 1. Supplying old static token keyword raises TypeError (token bypass eliminated)
    with pytest.raises(TypeError):
        DatasetContext(  # type: ignore[call-arg]
            dataset_version=valid_ctx.dataset_version,
            feature_schema_version=valid_ctx.feature_schema_version,
            target_schema_identity=valid_ctx.target_schema_identity,
            feature_bundle=valid_ctx.feature_bundle,
            ordered_feature_names=valid_ctx.ordered_feature_names,
            raw_source_sha256=valid_ctx.raw_source_sha256,
            canonical_dataset_fingerprint=valid_ctx.canonical_dataset_fingerprint,
            fingerprint_protocol_version=valid_ctx.fingerprint_protocol_version,
            row_ordering_policy=valid_ctx.row_ordering_policy,
            partition_identity=valid_ctx.partition_identity,
            row_count=valid_ctx.row_count,
            patient_count=valid_ctx.patient_count,
            access_mode=valid_ctx.access_mode,
            validation_report=valid_ctx.validation_report,
            _X=valid_ctx.X,
            _y=valid_ctx.y,
            _groups=valid_ctx.groups,
            _metadata=valid_ctx.metadata,
            _validated_construction_token="PHASE4_VALIDATED_CONTEXT",
        )

    base_kwargs = dict(
        dataset_version=valid_ctx.dataset_version,
        feature_schema_version=valid_ctx.feature_schema_version,
        target_schema_identity=valid_ctx.target_schema_identity,
        feature_bundle=valid_ctx.feature_bundle,
        ordered_feature_names=valid_ctx.ordered_feature_names,
        raw_source_sha256=valid_ctx.raw_source_sha256,
        canonical_dataset_fingerprint=valid_ctx.canonical_dataset_fingerprint,
        fingerprint_protocol_version=valid_ctx.fingerprint_protocol_version,
        row_ordering_policy=valid_ctx.row_ordering_policy,
        partition_identity=valid_ctx.partition_identity,
        row_count=valid_ctx.row_count,
        patient_count=valid_ctx.patient_count,
        access_mode=valid_ctx.access_mode,
        validation_report=valid_ctx.validation_report,
        _X=valid_ctx.X,
        _y=valid_ctx.y,
        _groups=valid_ctx.groups,
        _metadata=valid_ctx.metadata,
    )

    # 2. Invalid feature value even with matching recomputed fingerprint rejected
    bad_x = valid_ctx.X
    bad_x.iloc[0, bad_x.columns.get_loc("visit_count")] = -5
    fp_bad_x = compute_canonical_digest_from_frames(
        X=bad_x, y=valid_ctx.y, groups=valid_ctx.groups, metadata=valid_ctx.metadata,
        dataset_version="V2", feature_schema_version="2.0",
    )
    with pytest.raises(DataPipelineError) as e2:
        DatasetContext(**{**base_kwargs, "_X": bad_x, "canonical_dataset_fingerprint": fp_bad_x})
    assert e2.value.code == DataErrorCode.DATA_TYPE_INVALID

    # 3. Equal-length misaligned index / mismatched groups / duplicate row identities rejected
    mismatched_groups = valid_ctx.groups.iloc[::-1].reset_index(drop=True)
    with pytest.raises(DataPipelineError) as e3:
        DatasetContext(**{**base_kwargs, "_groups": mismatched_groups})
    assert e3.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    dup_meta = valid_ctx.metadata
    dup_meta.loc[1, "landmark_id"] = dup_meta.loc[0, "landmark_id"]
    with pytest.raises(DataPipelineError) as e4:
        DatasetContext(**{**base_kwargs, "_metadata": dup_meta})
    assert e4.value.code == DataErrorCode.DATA_DUPLICATE_LANDMARK

    # 4. Fabricated validation report (FAIL or mismatched counts) rejected
    bad_report = DatasetValidationReport(
        **{**valid_ctx.validation_report.__dict__, "row_count": 999}
    )
    with pytest.raises(DataPipelineError) as e5:
        DatasetContext(**{**base_kwargs, "validation_report": bad_report})
    assert e5.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # 5. Fabricated actual-release provenance on synthetic size rejected
    with pytest.raises(DataPipelineError) as e6:
        DatasetContext(
            **{
                **base_kwargs,
                "access_mode": "AUTHORIZED_V2_DEVELOPMENT",
                "source_category": "ACTUAL_V2_DEVELOPMENT",
                "actual_release_verification": "VERIFIED",
                "actual_data_authorization": "ESTABLISHED",
                "production_lineage_eligible": True,
                "raw_source_sha256": EXPECTED_RAW_TRAIN_SHA256,
            }
        )
    assert e6.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    # 6. Defensive deep copies protect internal X, y, groups, metadata, and validation_report
    ret_rep = valid_ctx.validation_report
    ret_rep.aggregate_missingness["age_years"] = 123456
    assert valid_ctx.validation_report.aggregate_missingness["age_years"] == 0
