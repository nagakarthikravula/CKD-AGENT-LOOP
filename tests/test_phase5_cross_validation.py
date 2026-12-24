"""Phase 5 grouped cross-validation tests (P01-P10, P28-P32)."""

from __future__ import annotations

import csv
import hashlib
import io
import shutil
from pathlib import Path

import numpy as np
import pytest

from ml.cross_validation import (
    CV_PROTOCOL_VERSION,
    EXPECTED_N_SPLITS,
    EXPECTED_RANDOM_STATE,
    EXPECTED_SHUFFLE,
    SPLIT_FINGERPRINT_FORMAT_VERSION,
    GroupedCVSplitCollection,
    GroupedFoldSplit,
    build_grouped_cv_splits,
    validate_grouped_cv_splits,
    verify_grouped_cv_reproducibility,
)
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.research_dataset import load_synthetic_research_test_dataset
from scripts.verify_development_dataset import _generate_synthetic_v2_like_csv_bytes


def _make_synthetic_context(tmp_path: Path, *, num_patients: int = 20, raw_bytes: bytes | None = None):
    repo_root = Path(__file__).resolve().parent.parent
    ws = tmp_path / "ws"
    (ws / "configs" / "ml").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "schema").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "datasets").mkdir(parents=True, exist_ok=True)
    shutil.copy2(repo_root / "configs" / "ml" / "development.yaml", ws / "configs" / "ml" / "development.yaml")
    for fname in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
        shutil.copy2(repo_root / "data" / "schema" / fname, ws / "data" / "schema" / fname)

    payload = raw_bytes if raw_bytes is not None else _generate_synthetic_v2_like_csv_bytes(num_patients=num_patients)
    sha = hashlib.sha256(payload).hexdigest()
    (ws / "data" / "datasets" / "train.csv").write_bytes(payload)
    return load_synthetic_research_test_dataset(
        disposable_project_root=ws,
        expected_raw_sha256=sha,
        research_mode_enabled=True,
        synthetic_test_authorized=True,
    )


def test_grouped_cv_split_invariants_and_reproducibility(tmp_path: Path) -> None:
    ctx = _make_synthetic_context(tmp_path, num_patients=20)
    splits = build_grouped_cv_splits(ctx)

    assert splits.cv_protocol_version == CV_PROTOCOL_VERSION == "v2-sgkf5-dev-1.0"
    assert splits.split_fingerprint_format_version == SPLIT_FINGERPRINT_FORMAT_VERSION
    assert splits.n_splits == EXPECTED_N_SPLITS == 5
    assert splits.shuffle is EXPECTED_SHUFFLE is True
    assert splits.random_state == EXPECTED_RANDOM_STATE == 42
    assert splits.grouping_key == "patient_id"
    assert splits.stratification_target == "simulated_decline_5pct_12m"
    assert splits.production_lineage_eligible is False
    assert splits.restricted_runtime_isolation_verified is False

    summary = validate_grouped_cv_splits(splits, dataset_context=ctx)
    assert summary["valid"] is True
    assert summary["five_folds_present"] is True
    assert summary["unique_held_out_rows"] == 60
    assert summary["unique_held_out_patients"] == 20
    assert summary["every_row_in_four_train_folds"] is True
    assert summary["zero_patient_overlap_all_folds"] is True
    assert summary["zero_row_overlap_all_folds"] is True
    assert summary["all_landmarks_grouped_together"] is True

    groups = ctx.groups.to_numpy(dtype=object)
    all_ho_rows: list[int] = []
    for f in splits.folds:
        tr_patients = set(groups[f.train_indices].tolist())
        ho_patients = set(groups[f.held_out_indices].tolist())
        assert tr_patients.isdisjoint(ho_patients)
        # All 3 landmarks for each held-out patient stay together
        for p in ho_patients:
            assert int(np.sum(groups[f.held_out_indices] == p)) == 3
        all_ho_rows.extend(f.held_out_indices.tolist())
        assert f.diagnostics.patient_overlap_count == 0
        assert f.diagnostics.row_overlap_count == 0

    assert sorted(all_ho_rows) == list(range(len(ctx.X)))

    repro = verify_grouped_cv_reproducibility(ctx)
    assert repro["reproducible"] is True
    assert repro["split_fingerprint"] == splits.split_fingerprint
    assert repro["folds_matched"] == [True, True, True, True, True]


def test_split_fingerprint_changes_on_dataset_or_index_mutation(tmp_path: Path) -> None:
    raw1 = _generate_synthetic_v2_like_csv_bytes(num_patients=20)
    ctx1 = _make_synthetic_context(tmp_path / "c1", raw_bytes=raw1)
    s1 = build_grouped_cv_splits(ctx1)

    # Perturb one age cell -> changes dataset_canonical_fingerprint -> changes split_fingerprint
    reader = csv.reader(io.StringIO(raw1.decode("utf-8"), newline=""))
    hdr = next(reader)
    rows = list(reader)
    age_idx = hdr.index("age_years")
    rows[0][age_idx] = f"{float(rows[0][age_idx]) + 2.5:.4f}"
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(hdr)
    writer.writerows(rows)
    raw2 = buf.getvalue().encode("utf-8")

    ctx2 = _make_synthetic_context(tmp_path / "c2", raw_bytes=raw2)
    s2 = build_grouped_cv_splits(ctx2)
    assert s2.split_fingerprint != s1.split_fingerprint


def test_invalid_cv_hyperparams_and_tampered_fold_rejected(tmp_path: Path) -> None:
    ctx = _make_synthetic_context(tmp_path, num_patients=20)

    with pytest.raises(DataPipelineError) as exc_n:
        build_grouped_cv_splits(ctx, n_splits=4)
    assert exc_n.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    with pytest.raises(DataPipelineError) as exc_rs:
        build_grouped_cv_splits(ctx, random_state=7)
    assert exc_rs.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    with pytest.raises(DataPipelineError) as exc_sh:
        build_grouped_cv_splits(ctx, shuffle=False)
    assert exc_sh.value.code == DataErrorCode.DATA_CONTEXT_INVALID

    splits = build_grouped_cv_splits(ctx)
    # Tamper Fold 0 by moving one held-out row into train_indices while keeping patient overlap
    f0 = splits.folds[0]
    bad_tr = np.sort(np.append(f0.train_indices, f0.held_out_indices[0]))
    bad_f0 = GroupedFoldSplit(
        fold_id=0,
        train_indices=bad_tr,
        held_out_indices=f0.held_out_indices,
        diagnostics=f0.diagnostics,
    )
    bad_collection = GroupedCVSplitCollection(
        cv_protocol_version=splits.cv_protocol_version,
        split_fingerprint_format_version=splits.split_fingerprint_format_version,
        splitter_name=splits.splitter_name,
        n_splits=splits.n_splits,
        shuffle=splits.shuffle,
        random_state=splits.random_state,
        grouping_key=splits.grouping_key,
        stratification_target=splits.stratification_target,
        dataset_canonical_fingerprint=splits.dataset_canonical_fingerprint,
        raw_source_sha256=splits.raw_source_sha256,
        provenance_mode=splits.provenance_mode,
        dataset_scope=splits.dataset_scope,
        split_fingerprint=splits.split_fingerprint,
        folds=(bad_f0,) + splits.folds[1:],
        overall_positive_rate=splits.overall_positive_rate,
        held_out_positive_rate_min=splits.held_out_positive_rate_min,
        held_out_positive_rate_max=splits.held_out_positive_rate_max,
        held_out_positive_rate_spread=splits.held_out_positive_rate_spread,
        fold_coverage_summary=splits.fold_coverage_summary,
        production_lineage_eligible=False,
        restricted_runtime_isolation_verified=False,
    )
    with pytest.raises(DataPipelineError) as exc_ov:
        validate_grouped_cv_splits(bad_collection, dataset_context=ctx)
    assert exc_ov.value.code == DataErrorCode.DATA_LEAKAGE_DETECTED

    with pytest.raises(DataPipelineError):
        GroupedCVSplitCollection(
            **{
                **splits.__dict__,
                "production_lineage_eligible": True,
            }
        )
