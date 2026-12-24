"""Synthetic test fixture helpers for Phase 4 and Phase 4.1 tests (never reads real datasets)."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from ml.config import (
    PRIMARY_TARGET_COLUMN,
    DevelopmentConfig,
    load_development_config,
)
from ml.config.schemas import VERIFIED_V2_BINARY_INDICATORS
from ml.data_context import DatasetContext
from ml.data_loader import load_synthetic_development_data
from ml.data_validator import EXPECTED_SOURCE_COLUMNS
from ml.dataset_fingerprint import (
    NULLABLE_HISTORICAL_FLOAT_PREDICTORS,
    ORDERED_V2_PREDICTORS,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_YAML_PATH = REPO_ROOT / "configs" / "ml" / "development.yaml"


def load_test_dev_config(tmp_path: Path) -> DevelopmentConfig:
    cfg_dst = tmp_path / "development.yaml"
    cfg_dst.write_text(DEFAULT_YAML_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    return load_development_config(cfg_dst, project_root=tmp_path, verify_dataset_exists=False)


def build_synthetic_rows(
    num_patients: int = 3,
    *,
    months: tuple[int, ...] = (0, 6, 12),
    constant_months_since_last_visit: bool = True,
) -> tuple[list[str], list[dict[str, str]]]:
    header = list(EXPECTED_SOURCE_COLUMNS)
    rows: list[dict[str, str]] = []
    for p_idx in range(num_patients):
        pid = f"PAT-{p_idx:04d}"
        for m_idx, month in enumerate(months):
            lid = f"LM-{p_idx:04d}-M{month:02d}"
            row: dict[str, str] = {
                "landmark_id": lid,
                "patient_id": pid,
                "prediction_month": str(month),
                "split": "train",
                PRIMARY_TARGET_COLUMN: str((p_idx + m_idx) % 2),
            }
            for f_idx, col in enumerate(ORDERED_V2_PREDICTORS):
                if col == "sex":
                    row[col] = "female" if p_idx % 2 == 0 else "male"
                elif col in VERIFIED_V2_BINARY_INDICATORS:
                    row[col] = str((p_idx + f_idx) % 2)
                elif col == "visit_count":
                    row[col] = str(m_idx + 1)
                elif col == "months_since_last_visit":
                    row[col] = "0.0" if constant_months_since_last_visit else f"{m_idx * 1.5:.1f}"
                elif col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS:
                    if month == 0 or (month == 6 and col == "egfr_change_12m"):
                        row[col] = ""
                    else:
                        row[col] = f"{0.25 * (m_idx + 1) + 0.05 * p_idx:.4f}"
                else:
                    row[col] = f"{10.0 + f_idx * 0.5 + p_idx * 0.1:.4f}"
            rows.append(row)
    return header, rows


def rows_to_csv_bytes(header: list[str], rows: list[dict[str, str]]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(header)
    for r in rows:
        writer.writerow([r[col] for col in header])
    return buf.getvalue().encode("utf-8")


def load_synthetic_from_rows(
    tmp_path: Path,
    header: list[str],
    rows: list[dict[str, str]],
    *,
    enforce_v2_landmark_missingness: bool = True,
    require_3_landmarks_per_patient: bool = True,
    max_source_bytes: int = 64 * 1024 * 1024,
) -> tuple[bytes, DatasetContext]:
    cfg = load_test_dev_config(tmp_path)
    raw_bytes = rows_to_csv_bytes(header, rows)
    ctx = load_synthetic_development_data(
        raw_bytes,
        config=cfg,
        enforce_v2_landmark_missingness=enforce_v2_landmark_missingness,
        require_3_landmarks_per_patient=require_3_landmarks_per_patient,
        max_source_bytes=max_source_bytes,
    )
    return raw_bytes, ctx
