"""Deterministic synthetic fixtures independent of all project datasets (M3-A17)."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from judge_foundation.artifact_integrity import TrustedArtifactMetadata
from judge_foundation.metrics import compute_binary_metrics


@dataclass(frozen=True)
class SyntheticBinaryDataset:
    fixture_id: str
    y_true: tuple[int, ...]
    y_prob: tuple[float, ...]
    threshold: float = 0.5


def fixture_perfect_binary() -> SyntheticBinaryDataset:
    return SyntheticBinaryDataset("syn_perfect", (0, 0, 1, 1, 0, 1), (0.05, 0.15, 0.85, 0.95, 0.10, 0.90))


def fixture_poor_binary() -> SyntheticBinaryDataset:
    return SyntheticBinaryDataset("syn_poor", (0, 0, 1, 1), (0.85, 0.75, 0.25, 0.15))


def fixture_tied_probabilities() -> SyntheticBinaryDataset:
    return SyntheticBinaryDataset("syn_tied", (1, 1, 0, 0, 1, 0), (0.9, 0.5, 0.5, 0.5, 0.2, 0.1))


def fixture_constant_probabilities() -> SyntheticBinaryDataset:
    return SyntheticBinaryDataset("syn_constant", (0, 1, 0, 1), (0.5, 0.5, 0.5, 0.5))


def fixture_imbalanced_labels() -> SyntheticBinaryDataset:
    return SyntheticBinaryDataset("syn_imbalanced", (0, 0, 0, 0, 0, 0, 0, 0, 1, 1), (0.1, 0.2, 0.3, 0.4, 0.45, 0.2, 0.15, 0.6, 0.8, 0.9))


def fixture_single_class_all_zero() -> SyntheticBinaryDataset:
    return SyntheticBinaryDataset("syn_single_zero", (0, 0, 0, 0), (0.1, 0.2, 0.6, 0.8))


def fixture_threshold_boundary() -> SyntheticBinaryDataset:
    return SyntheticBinaryDataset("syn_threshold_edge", (0, 1, 0, 1), (0.499999, 0.5, 0.5, 0.500001), threshold=0.5)


def fixture_invalid_nan_prob() -> dict[str, Any]:
    return {"fixture_id": "syn_invalid_nan", "y_true": [0, 1], "y_prob": [0.2, math.nan]}


def fixture_metric_mismatch_summary() -> tuple[SyntheticBinaryDataset, dict[str, Any]]:
    ds = fixture_perfect_binary()
    summary = compute_binary_metrics(ds.y_true, ds.y_prob, threshold=ds.threshold).to_dict()
    summary["auroc"] = 0.5  # Deliberate synthetic mismatch
    return ds, summary


def create_harmless_artifact_bundle(root: Path) -> list[TrustedArtifactMetadata]:
    """Create harmless synthetic .txt/.json/.bin files and trusted metadata."""
    root.mkdir(parents=True, exist_ok=True)
    files = {
        "syn_bundle/metadata.json": b'{"artifact_id":"syn_art_01","synthetic_only":true}\n',
        "syn_bundle/payload.bin": b"SYNTHETIC_BINARY_PLACEHOLDER_BYTES_0123456789",
        "notes.txt": b"Synthetic integrity test note.\n",
    }
    entries: list[TrustedArtifactMetadata] = []
    for rel, content in sorted(files.items()):
        fp = root / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_bytes(content)
        entries.append(
            TrustedArtifactMetadata(
                relative_path=rel,
                expected_sha256=hashlib.sha256(content).hexdigest().lower(),
                expected_size_bytes=len(content),
                trusted_source_tag="synthetic_fixture_trusted",
            )
        )
    return entries


def fixture_synthetic_policy_dicts() -> dict[str, dict[str, Any]]:
    pass_cfg = {
        "policy_id": "syn_fixture_policy_pass",
        "policy_version": "1.0.0-synthetic",
        "synthetic_only": True,
        "require_integrity_pass": True,
        "require_consistency_pass": True,
        "rules": [
            {"rule_id": "r_auroc", "metric": "auroc", "operator": "ge", "threshold": 0.70, "required": True},
            {"rule_id": "r_brier", "metric": "brier_score", "operator": "le", "threshold": 0.30, "required": True},
        ],
        "baseline_comparisons": [
            {"rule_id": "b_auroc", "metric": "auroc", "operator": "gt", "min_margin": 0.05, "required": True},
        ],
    }
    fail_cfg = {
        **pass_cfg,
        "policy_id": "syn_fixture_policy_fail",
        "rules": [
            {"rule_id": "r_auroc", "metric": "auroc", "operator": "ge", "threshold": 0.99, "required": True},
        ],
    }
    return {"pass": pass_cfg, "fail": fail_cfg}


def fixture_privacy_leakage_attempt() -> dict[str, Any]:
    return {
        "notice": "SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY",
        "synthetic_only": True,
        "operation_id": "syn_op_leak_test",
        "y_true": [0, 1, 0, 1],
        "dataset_path": r"C:\Users\fake\restricted\data.parquet",
        "api_key": "SYNTHETIC_SECRET_FAKE_VALUE_DO_NOT_LEAK",
    }
