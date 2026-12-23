"""Deterministic patient-grouped 5-fold cross-validation (`v2-sgkf5-dev-1.0`).

Implements internal development CV strictly using
`sklearn.model_selection.StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42)`
with row-level binary target `simulated_decline_5pct_12m` and patient-level
groups `patient_id`. Enforces zero patient overlap, complete landmark co-location,
unique held-out coverage across all 5 folds, and deterministic split fingerprinting.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.model_selection import StratifiedGroupKFold

from ml.config import PRIMARY_TARGET_COLUMN
from ml.data_errors import DataErrorCode, DataPipelineError
from ml.research_dataset import RESEARCH_DATASET_SCOPE, ResearchDatasetContext

CV_PROTOCOL_VERSION = "v2-sgkf5-dev-1.0"
SPLIT_FINGERPRINT_FORMAT_VERSION = "m1-split-fingerprint-v1"
EXPECTED_SPLITTER_NAME = "StratifiedGroupKFold"
EXPECTED_N_SPLITS = 5
EXPECTED_SHUFFLE = True
EXPECTED_RANDOM_STATE = 42
GROUPING_KEY = "patient_id"
STRATIFICATION_TARGET = PRIMARY_TARGET_COLUMN


@dataclass(frozen=True)
class FoldDistributionDiagnostic:
    """Sanitized per-fold aggregate diagnostics without row IDs or patient identifiers."""

    fold_id: int
    train_row_count: int
    held_out_row_count: int
    train_patient_count: int
    held_out_patient_count: int
    train_positive_count: int
    train_negative_count: int
    held_out_positive_count: int
    held_out_negative_count: int
    train_positive_rate: float
    held_out_positive_rate: float
    abs_rate_diff_from_overall: float
    patient_overlap_count: int
    row_overlap_count: int


@dataclass(frozen=True, init=False)
class GroupedFoldSplit:
    """Immutable single-fold split with defensive index array accessors."""

    fold_id: int
    _train_indices: np.ndarray
    _held_out_indices: np.ndarray
    diagnostics: FoldDistributionDiagnostic

    def __init__(
        self,
        *,
        fold_id: int,
        train_indices: np.ndarray,
        held_out_indices: np.ndarray,
        diagnostics: FoldDistributionDiagnostic,
    ) -> None:
        tr = np.array(train_indices, dtype=np.int64, copy=True)
        ho = np.array(held_out_indices, dtype=np.int64, copy=True)
        tr.setflags(write=False)
        ho.setflags(write=False)
        object.__setattr__(self, "fold_id", int(fold_id))
        object.__setattr__(self, "_train_indices", tr)
        object.__setattr__(self, "_held_out_indices", ho)
        object.__setattr__(self, "diagnostics", diagnostics)

    @property
    def train_indices(self) -> np.ndarray:
        return np.array(self._train_indices, dtype=np.int64, copy=True)

    @property
    def held_out_indices(self) -> np.ndarray:
        return np.array(self._held_out_indices, dtype=np.int64, copy=True)


@dataclass(frozen=True)
class GroupedCVSplitCollection:
    """Validated five-fold patient-grouped CV split bundle with deterministic split fingerprint."""

    cv_protocol_version: str
    split_fingerprint_format_version: str
    splitter_name: str
    n_splits: int
    shuffle: bool
    random_state: int
    grouping_key: str
    stratification_target: str
    dataset_canonical_fingerprint: str
    raw_source_sha256: str
    provenance_mode: str
    dataset_scope: str
    split_fingerprint: str
    folds: tuple[GroupedFoldSplit, ...]
    overall_positive_rate: float
    held_out_positive_rate_min: float
    held_out_positive_rate_max: float
    held_out_positive_rate_spread: float
    fold_coverage_summary: dict[str, Any]
    production_lineage_eligible: bool = False
    restricted_runtime_isolation_verified: bool = False

    def __post_init__(self) -> None:
        if self.production_lineage_eligible is not False or self.restricted_runtime_isolation_verified is not False:
            raise DataPipelineError(
                DataErrorCode.DATA_CONTEXT_INVALID,
                "Grouped CV splits cannot assert production lineage or restricted OS isolation.",
            )
        if self.cv_protocol_version != CV_PROTOCOL_VERSION:
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Invalid CV protocol version.")
        object.__setattr__(self, "fold_coverage_summary", dict(self.fold_coverage_summary))


def _pack_str(s: str) -> bytes:
    b = s.encode("utf-8", errors="strict")
    return struct.pack(">I", len(b)) + b


def compute_split_fingerprint(
    *,
    dataset_canonical_fingerprint: str,
    cv_protocol_version: str,
    splitter_name: str,
    n_splits: int,
    shuffle: bool,
    random_state: int,
    folds_indices: list[tuple[int, np.ndarray, np.ndarray]],
) -> str:
    """Compute canonical SHA-256 binding dataset fingerprint, CV config, and ordered fold indices."""
    h = hashlib.sha256()
    for s in (
        SPLIT_FINGERPRINT_FORMAT_VERSION,
        dataset_canonical_fingerprint,
        cv_protocol_version,
        splitter_name,
    ):
        h.update(_pack_str(s))
    h.update(struct.pack(">IBi", n_splits, int(bool(shuffle)), random_state))
    h.update(struct.pack(">I", len(folds_indices)))
    for fold_id, tr_idx, ho_idx in folds_indices:
        h.update(struct.pack(">I", fold_id))
        tr_bytes = np.asarray(tr_idx, dtype="<i8").tobytes()
        ho_bytes = np.asarray(ho_idx, dtype="<i8").tobytes()
        h.update(struct.pack(">Q", len(tr_idx)) + tr_bytes)
        h.update(struct.pack(">Q", len(ho_idx)) + ho_bytes)
    return h.hexdigest()


def build_grouped_cv_splits(
    dataset_context: ResearchDatasetContext,
    *,
    n_splits: int = EXPECTED_N_SPLITS,
    shuffle: bool = EXPECTED_SHUFFLE,
    random_state: int = EXPECTED_RANDOM_STATE,
) -> GroupedCVSplitCollection:
    """Generate and immediately validate deterministic 5-fold patient-grouped CV splits."""
    if not isinstance(dataset_context, ResearchDatasetContext):
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "build_grouped_cv_splits requires a validated ResearchDatasetContext.",
        )
    dataset_context.verify_integrity()
    if dataset_context.dataset_scope != RESEARCH_DATASET_SCOPE or dataset_context.production_lineage_eligible is not False:
        raise DataPipelineError(DataErrorCode.DATA_ACCESS_DENIED, "Invalid research dataset scope or provenance.")

    if isinstance(n_splits, bool) or n_splits != EXPECTED_N_SPLITS:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            f"Unsupported n_splits={n_splits!r}; v2-sgkf5-dev-1.0 strictly requires n_splits=5.",
        )
    if shuffle is not EXPECTED_SHUFFLE or isinstance(random_state, bool) or random_state != EXPECTED_RANDOM_STATE:
        raise DataPipelineError(
            DataErrorCode.DATA_CONTEXT_INVALID,
            "v2-sgkf5-dev-1.0 strictly requires shuffle=True and random_state=42.",
        )

    X = dataset_context.X
    y = dataset_context.y
    groups = dataset_context.groups
    n_rows = len(X)
    y_arr = y.to_numpy(dtype=np.int64, copy=False)
    g_arr = groups.to_numpy(dtype=object, copy=False)

    splitter = StratifiedGroupKFold(n_splits=n_splits, shuffle=shuffle, random_state=random_state)
    raw_folds = list(splitter.split(X, y_arr, g_arr))
    if len(raw_folds) != EXPECTED_N_SPLITS:
        raise DataPipelineError(
            DataErrorCode.DATA_PATIENT_GROUP_INVALID,
            f"StratifiedGroupKFold produced {len(raw_folds)} folds instead of 5.",
        )

    overall_pos = int(np.sum(y_arr == 1))
    overall_rate = overall_pos / float(n_rows)

    folds_objs: list[GroupedFoldSplit] = []
    fp_inputs: list[tuple[int, np.ndarray, np.ndarray]] = []
    for fold_id, (tr_raw, ho_raw) in enumerate(raw_folds):
        tr_idx = np.sort(np.asarray(tr_raw, dtype=np.int64))
        ho_idx = np.sort(np.asarray(ho_raw, dtype=np.int64))
        if len(tr_idx) == 0 or len(ho_idx) == 0:
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, f"Fold {fold_id} contains an empty partition.")

        tr_groups = set(g_arr[tr_idx].tolist())
        ho_groups = set(g_arr[ho_idx].tolist())
        patient_overlap = len(tr_groups & ho_groups)
        row_overlap = len(set(tr_idx.tolist()) & set(ho_idx.tolist()))

        y_tr = y_arr[tr_idx]
        y_ho = y_arr[ho_idx]
        tr_pos = int(np.sum(y_tr == 1))
        tr_neg = int(len(y_tr) - tr_pos)
        ho_pos = int(np.sum(y_ho == 1))
        ho_neg = int(len(y_ho) - ho_pos)
        tr_rate = tr_pos / float(len(y_tr))
        ho_rate = ho_pos / float(len(y_ho))

        diag = FoldDistributionDiagnostic(
            fold_id=fold_id,
            train_row_count=int(len(tr_idx)),
            held_out_row_count=int(len(ho_idx)),
            train_patient_count=int(len(tr_groups)),
            held_out_patient_count=int(len(ho_groups)),
            train_positive_count=tr_pos,
            train_negative_count=tr_neg,
            held_out_positive_count=ho_pos,
            held_out_negative_count=ho_neg,
            train_positive_rate=tr_rate,
            held_out_positive_rate=ho_rate,
            abs_rate_diff_from_overall=abs(ho_rate - overall_rate),
            patient_overlap_count=patient_overlap,
            row_overlap_count=row_overlap,
        )
        folds_objs.append(GroupedFoldSplit(fold_id=fold_id, train_indices=tr_idx, held_out_indices=ho_idx, diagnostics=diag))
        fp_inputs.append((fold_id, tr_idx, ho_idx))

    split_fp = compute_split_fingerprint(
        dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
        cv_protocol_version=CV_PROTOCOL_VERSION,
        splitter_name=EXPECTED_SPLITTER_NAME,
        n_splits=n_splits,
        shuffle=shuffle,
        random_state=random_state,
        folds_indices=fp_inputs,
    )

    ho_rates = [f.diagnostics.held_out_positive_rate for f in folds_objs]
    coverage_summary: dict[str, Any] = {
        "total_rows": n_rows,
        "total_patients": int(dataset_context.patient_count),
        "held_out_row_counts": [f.diagnostics.held_out_row_count for f in folds_objs],
        "held_out_patient_counts": [f.diagnostics.held_out_patient_count for f in folds_objs],
        "held_out_positive_sum": sum(f.diagnostics.held_out_positive_count for f in folds_objs),
        "held_out_negative_sum": sum(f.diagnostics.held_out_negative_count for f in folds_objs),
    }

    collection = GroupedCVSplitCollection(
        cv_protocol_version=CV_PROTOCOL_VERSION,
        split_fingerprint_format_version=SPLIT_FINGERPRINT_FORMAT_VERSION,
        splitter_name=EXPECTED_SPLITTER_NAME,
        n_splits=n_splits,
        shuffle=shuffle,
        random_state=random_state,
        grouping_key=GROUPING_KEY,
        stratification_target=STRATIFICATION_TARGET,
        dataset_canonical_fingerprint=dataset_context.canonical_dataset_fingerprint,
        raw_source_sha256=dataset_context.raw_source_sha256,
        provenance_mode=dataset_context.provenance_mode,
        dataset_scope=dataset_context.dataset_scope,
        split_fingerprint=split_fp,
        folds=tuple(folds_objs),
        overall_positive_rate=overall_rate,
        held_out_positive_rate_min=min(ho_rates),
        held_out_positive_rate_max=max(ho_rates),
        held_out_positive_rate_spread=max(ho_rates) - min(ho_rates),
        fold_coverage_summary=coverage_summary,
        production_lineage_eligible=False,
        restricted_runtime_isolation_verified=False,
    )
    validated_summary = validate_grouped_cv_splits(collection, dataset_context=dataset_context)
    return GroupedCVSplitCollection(
        cv_protocol_version=collection.cv_protocol_version,
        split_fingerprint_format_version=collection.split_fingerprint_format_version,
        splitter_name=collection.splitter_name,
        n_splits=collection.n_splits,
        shuffle=collection.shuffle,
        random_state=collection.random_state,
        grouping_key=collection.grouping_key,
        stratification_target=collection.stratification_target,
        dataset_canonical_fingerprint=collection.dataset_canonical_fingerprint,
        raw_source_sha256=collection.raw_source_sha256,
        provenance_mode=collection.provenance_mode,
        dataset_scope=collection.dataset_scope,
        split_fingerprint=collection.split_fingerprint,
        folds=collection.folds,
        overall_positive_rate=collection.overall_positive_rate,
        held_out_positive_rate_min=collection.held_out_positive_rate_min,
        held_out_positive_rate_max=collection.held_out_positive_rate_max,
        held_out_positive_rate_spread=collection.held_out_positive_rate_spread,
        fold_coverage_summary=validated_summary,
        production_lineage_eligible=False,
        restricted_runtime_isolation_verified=False,
    )


def validate_grouped_cv_splits(
    splits: GroupedCVSplitCollection,
    *,
    dataset_context: ResearchDatasetContext,
) -> dict[str, Any]:
    """Independently verify every Section 11 invariant across all 5 grouped folds."""
    if not isinstance(splits, GroupedCVSplitCollection) or not isinstance(dataset_context, ResearchDatasetContext):
        raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Valid GroupedCVSplitCollection and ResearchDatasetContext required.")
    dataset_context.verify_integrity()

    if splits.dataset_canonical_fingerprint != dataset_context.canonical_dataset_fingerprint or splits.raw_source_sha256 != dataset_context.raw_source_sha256:
        raise DataPipelineError(DataErrorCode.DATA_FINGERPRINT_ERROR, "Split identity mismatches dataset_context.")
    if len(splits.folds) != EXPECTED_N_SPLITS:
        raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Expected exactly 5 grouped folds.")

    y_arr = dataset_context.y.to_numpy(dtype=np.int64, copy=False)
    g_arr = dataset_context.groups.to_numpy(dtype=object, copy=False)
    n_rows = len(y_arr)
    all_patients = set(g_arr.tolist())
    full_row_set = set(range(n_rows))

    # Map each patient -> set of row indices so landmark co-location is verified exhaustively
    patient_to_rows: dict[str, set[int]] = {}
    for idx, pid in enumerate(g_arr.tolist()):
        patient_to_rows.setdefault(pid, set()).add(idx)

    held_out_row_counts: dict[int, int] = {}
    train_row_appearance: dict[int, int] = {}
    held_out_patient_counts: dict[str, int] = {}
    ho_pos_total = 0
    ho_neg_total = 0
    fp_inputs: list[tuple[int, np.ndarray, np.ndarray]] = []

    for expected_fold_id, fold in enumerate(splits.folds):
        if fold.fold_id != expected_fold_id:
            raise DataPipelineError(DataErrorCode.DATA_CONTEXT_INVALID, "Fold identifiers must be ordered 0..4.")
        tr = fold.train_indices
        ho = fold.held_out_indices
        if tr.ndim != 1 or ho.ndim != 1 or len(tr) == 0 or len(ho) == 0:
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Empty or non-1D fold indices.")
        if np.any(tr < 0) or np.any(tr >= n_rows) or np.any(ho < 0) or np.any(ho >= n_rows):
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Out-of-range fold index detected.")

        tr_list = tr.tolist()
        ho_list = ho.tolist()
        tr_set = set(tr_list)
        ho_set = set(ho_list)
        if len(tr_set) != len(tr_list) or len(ho_set) != len(ho_list):
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Duplicate index inside train or held-out fold.")
        if tr_set & ho_set:
            raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Row overlap detected between train and held-out partitions.")
        if (tr_set | ho_set) != full_row_set:
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Fold does not cover full dataset.")

        tr_patients = set(g_arr[tr].tolist())
        ho_patients = set(g_arr[ho].tolist())
        if tr_patients & ho_patients:
            raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Patient overlap detected between train and held-out folds.")
        if (tr_patients | ho_patients) != all_patients:
            raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Fold patients do not cover full patient cohort.")

        # Every patient's landmarks must stay wholly in train or wholly in held_out
        for pid in tr_patients:
            if not patient_to_rows[pid].issubset(tr_set):
                raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Patient landmarks split across partitions.")
        for pid in ho_patients:
            if not patient_to_rows[pid].issubset(ho_set):
                raise DataPipelineError(DataErrorCode.DATA_LEAKAGE_DETECTED, "Patient landmarks split across partitions.")

        y_tr = y_arr[tr]
        y_ho = y_arr[ho]
        if len(set(y_tr.tolist())) < 2 or len(set(y_ho.tolist())) < 2:
            raise DataPipelineError(DataErrorCode.DATA_TARGET_INVALID, "Fold partition lacks both binary target classes.")

        ho_pos = int(np.sum(y_ho == 1))
        ho_neg = int(len(y_ho) - ho_pos)
        ho_pos_total += ho_pos
        ho_neg_total += ho_neg

        for r in ho_list:
            held_out_row_counts[r] = held_out_row_counts.get(r, 0) + 1
        for r in tr_list:
            train_row_appearance[r] = train_row_appearance.get(r, 0) + 1
        for pid in ho_patients:
            held_out_patient_counts[pid] = held_out_patient_counts.get(pid, 0) + 1

        fp_inputs.append((fold.fold_id, tr, ho))

    if set(held_out_row_counts.keys()) != full_row_set or any(v != 1 for v in held_out_row_counts.values()):
        raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Every row must appear in exactly one held-out fold.")
    if set(train_row_appearance.keys()) != full_row_set or any(v != 4 for v in train_row_appearance.values()):
        raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Every row must appear in exactly four training folds.")
    if set(held_out_patient_counts.keys()) != all_patients or any(v != 1 for v in held_out_patient_counts.values()):
        raise DataPipelineError(DataErrorCode.DATA_PATIENT_GROUP_INVALID, "Every patient must appear in exactly one held-out fold.")

    expected_pos = int(np.sum(y_arr == 1))
    expected_neg = int(n_rows - expected_pos)
    if ho_pos_total != expected_pos or ho_neg_total != expected_neg:
        raise DataPipelineError(DataErrorCode.DATA_TARGET_INVALID, "Held-out class totals mismatch dataset target distribution.")

    recomputed_fp = compute_split_fingerprint(
        dataset_canonical_fingerprint=splits.dataset_canonical_fingerprint,
        cv_protocol_version=splits.cv_protocol_version,
        splitter_name=splits.splitter_name,
        n_splits=splits.n_splits,
        shuffle=splits.shuffle,
        random_state=splits.random_state,
        folds_indices=fp_inputs,
    )
    if recomputed_fp != splits.split_fingerprint:
        raise DataPipelineError(DataErrorCode.DATA_FINGERPRINT_ERROR, "Split fingerprint mismatch during validation.")

    return {
        "valid": True,
        "five_folds_present": True,
        "total_rows": n_rows,
        "total_patients": len(all_patients),
        "unique_held_out_rows": len(held_out_row_counts),
        "unique_held_out_patients": len(held_out_patient_counts),
        "held_out_positive_sum": ho_pos_total,
        "held_out_negative_sum": ho_neg_total,
        "every_row_in_four_train_folds": True,
        "zero_patient_overlap_all_folds": True,
        "zero_row_overlap_all_folds": True,
        "all_landmarks_grouped_together": True,
        "split_fingerprint_verified": True,
    }


def verify_grouped_cv_reproducibility(dataset_context: ResearchDatasetContext) -> dict[str, Any]:
    """Build grouped CV splits twice independently and assert exact index & fingerprint equality."""
    s1 = build_grouped_cv_splits(dataset_context)
    s2 = build_grouped_cv_splits(dataset_context)
    per_fold_match = [
        np.array_equal(f1.train_indices, f2.train_indices)
        and np.array_equal(f1.held_out_indices, f2.held_out_indices)
        and f1.diagnostics == f2.diagnostics
        for f1, f2 in zip(s1.folds, s2.folds)
    ]
    if not all(per_fold_match) or s1.split_fingerprint != s2.split_fingerprint:
        raise DataPipelineError(DataErrorCode.DATA_FINGERPRINT_ERROR, "Grouped CV split reproduction mismatch.")
    return {
        "reproducible": True,
        "split_fingerprint": s1.split_fingerprint,
        "cv_protocol_version": s1.cv_protocol_version,
        "folds_matched": per_fold_match,
    }
