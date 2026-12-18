"""Phase 4 tests for Category I & Section 28: canonical dataset fingerprint protocol & golden vectors."""

from __future__ import annotations

import hashlib
import math
import struct
from pathlib import Path

import pytest

from ml.data_errors import DataPipelineError
from ml.dataset_fingerprint import (
    DATASET_FINGERPRINT_PROTOCOL_VERSION,
    ORDERED_V2_PREDICTORS,
    ROW_ORDERING_POLICY,
    TARGET_SCHEMA_IDENTITY,
    V2_PREDICTOR_SEMANTIC_TYPES,
    compute_canonical_digest_from_frames,
    compute_dataset_fingerprint,
    encode_canonical_binary,
    encode_canonical_float,
    encode_canonical_int,
    encode_canonical_str,
)
from tests.phase4_fixtures import build_synthetic_rows, load_synthetic_from_rows


def test_fingerprint_determinism_and_row_permutation_invariance(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=2)

    _, ctx1 = load_synthetic_from_rows(tmp_path, header, rows)
    _, ctx2 = load_synthetic_from_rows(tmp_path, header, list(reversed(rows)))

    assert ctx1.raw_source_sha256 != ctx2.raw_source_sha256
    assert ctx1.canonical_dataset_fingerprint == ctx2.canonical_dataset_fingerprint
    assert compute_dataset_fingerprint(ctx1) == ctx1.canonical_dataset_fingerprint
    assert compute_dataset_fingerprint(ctx1) == compute_dataset_fingerprint(ctx2)


def test_fingerprint_sensitivity_to_every_semantic_change(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=2)
    _, ctx_base = load_synthetic_from_rows(tmp_path, header, rows)
    fp_base = ctx_base.canonical_dataset_fingerprint

    # 1. Predictor value change
    r_val = [{**r} for r in rows]
    r_val[0]["age_years"] = "99.5"
    assert load_synthetic_from_rows(tmp_path, header, r_val)[1].canonical_dataset_fingerprint != fp_base

    # 2. Target value change
    r_tgt = [{**r} for r in rows]
    r_tgt[0]["simulated_decline_5pct_12m"] = "1" if r_tgt[0]["simulated_decline_5pct_12m"] == "0" else "0"
    assert load_synthetic_from_rows(tmp_path, header, r_tgt)[1].canonical_dataset_fingerprint != fp_base

    # 3. Patient identity change
    r_pat = [{**r} for r in rows]
    for r in r_pat[:3]:
        r["patient_id"] = "PAT-CHANGED"
    assert load_synthetic_from_rows(tmp_path, header, r_pat)[1].canonical_dataset_fingerprint != fp_base

    # 4. Landmark identity change
    r_lm = [{**r} for r in rows]
    r_lm[0]["landmark_id"] = "LM-CHANGED"
    assert load_synthetic_from_rows(tmp_path, header, r_lm)[1].canonical_dataset_fingerprint != fp_base

    # 5. Prediction month change (with landmark missingness enforcement off to isolate month sensitivity)
    r_pm = [{**r} for r in rows]
    r_pm[1]["prediction_month"], r_pm[2]["prediction_month"] = "12", "6"
    assert (
        load_synthetic_from_rows(
            tmp_path, header, r_pm, enforce_v2_landmark_missingness=False
        )[1].canonical_dataset_fingerprint
        != fp_base
    )

    # 6. Feature order, schema version, target schema identity, partition identity changes
    fp_schema = compute_canonical_digest_from_frames(
        X=ctx_base.X,
        y=ctx_base.y,
        groups=ctx_base.groups,
        metadata=ctx_base.metadata,
        dataset_version="V2",
        feature_schema_version="2.1",
    )
    assert fp_schema != fp_base

    fp_tschema = compute_canonical_digest_from_frames(
        X=ctx_base.X,
        y=ctx_base.y,
        groups=ctx_base.groups,
        metadata=ctx_base.metadata,
        dataset_version="V2",
        feature_schema_version="2.0",
        target_schema_identity="other_target:binary:12m",
    )
    assert fp_tschema != fp_base

    fp_part = compute_canonical_digest_from_frames(
        X=ctx_base.X,
        y=ctx_base.y,
        groups=ctx_base.groups,
        metadata=ctx_base.metadata,
        dataset_version="V2",
        feature_schema_version="2.0",
        partition_identity="other_partition",
    )
    assert fp_part != fp_base

    with pytest.raises(DataPipelineError):
        compute_canonical_digest_from_frames(
            X=ctx_base.X,
            y=ctx_base.y,
            groups=ctx_base.groups,
            metadata=ctx_base.metadata,
            dataset_version="V2",
            feature_schema_version="2.0",
            ordered_predictors=tuple(reversed(ORDERED_V2_PREDICTORS)),
        )


def test_canonical_encoding_disambiguation_and_signed_zero() -> None:
    encodings = {
        encode_canonical_float(None, allow_missing=True),
        encode_canonical_float(0.0, allow_missing=True),
        encode_canonical_int(0),
        encode_canonical_str("0"),
        encode_canonical_binary(0),
    }
    assert len(encodings) == 5
    assert encode_canonical_float(-0.0, allow_missing=False) == encode_canonical_float(0.0, allow_missing=False)


def test_synthetic_golden_vector_reproduces_independently(tmp_path: Path) -> None:
    header, rows = build_synthetic_rows(num_patients=1)
    _, ctx = load_synthetic_from_rows(tmp_path, header, rows)

    def p_str(s: str) -> bytes:
        b = s.encode("utf-8")
        return b"S" + struct.pack(">I", len(b)) + b

    def p_int(i: int) -> bytes:
        return b"I" + struct.pack(">q", i)

    def p_bin(bval: int) -> bytes:
        return b"B" + (b"\x01" if bval == 1 else b"\x00")

    def p_flt(fval: float | None) -> bytes:
        if fval is None:
            return b"N"
        if fval == 0.0:
            fval = 0.0
        return b"F" + struct.pack(">d", fval)

    buf = [
        b"CKD_CANONICAL_DATASET_V1",
        p_str(DATASET_FINGERPRINT_PROTOCOL_VERSION),
        p_str("V2"),
        p_str("2.0"),
        p_str(TARGET_SCHEMA_IDENTITY),
        p_str("full_v2"),
        p_str("train"),
        p_str(ROW_ORDERING_POLICY),
        p_int(3),
        p_int(37),
    ]
    for col in ORDERED_V2_PREDICTORS:
        buf.append(p_str(col))
        buf.append(p_str(V2_PREDICTOR_SEMANTIC_TYPES[col]))

    x_df = ctx.X
    y_s = ctx.y
    m_df = ctx.metadata
    for i in range(3):
        buf.append(p_str(str(m_df["landmark_id"].iloc[i])))
        buf.append(p_str(str(m_df["patient_id"].iloc[i])))
        buf.append(p_int(int(m_df["prediction_month"].iloc[i])))
        buf.append(p_str(str(m_df["split"].iloc[i])))
        buf.append(p_bin(int(y_s.iloc[i])))
        for col in ORDERED_V2_PREDICTORS:
            st = V2_PREDICTOR_SEMANTIC_TYPES[col]
            v = x_df[col].iloc[i]
            if st == "S":
                buf.append(p_str(str(v)))
            elif st == "B":
                buf.append(p_bin(int(v)))
            elif st == "I":
                buf.append(p_int(int(v)))
            else:
                fv = float(v)
                buf.append(p_flt(None if math.isnan(fv) else fv))

    expected_golden_sha = hashlib.sha256(b"".join(buf)).hexdigest()
    assert ctx.canonical_dataset_fingerprint == expected_golden_sha
