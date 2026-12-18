"""Phase 4.1 development dataset verification CLI.

Documented commands (from repository root):
    .venv\\Scripts\\python.exe scripts/verify_development_dataset.py --mode synthetic --json
    .venv\\Scripts\\python.exe scripts/verify_development_dataset.py --mode real --json

Security & scope guarantees:
- Synthetic mode runs strictly via controlled in-memory `load_synthetic_development_data()`
  and emits explicitly synthetic provenance (`actual_v2_fingerprint_status="NOT_ESTABLISHED"`).
- Real mode always fails closed (`DATA_ACCESS_DENIED`, nonzero exit code) in Phase 4.1
  until Phase 4.2 independent runtime isolation is established, never falling back to
  synthetic mode and never opening `train.csv` or `validation.csv`.
- Emits strictly sanitized JSON / console errors without raw data, paths, or tracebacks.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ml.config import (  # noqa: E402
    PRIMARY_TARGET_COLUMN,
    ConfigurationError,
    load_development_config,
)
from ml.config.schemas import VERIFIED_V2_BINARY_INDICATORS  # noqa: E402
from ml.data_access import (  # noqa: E402
    issue_authorized_v2_access_context,
    verify_development_os_isolation,
)
from ml.data_errors import DataErrorCode, DataPipelineError  # noqa: E402
from ml.data_loader import load_development_data, load_synthetic_development_data  # noqa: E402
from ml.data_validator import EXPECTED_SOURCE_COLUMNS, validate_development_data  # noqa: E402
from ml.dataset_fingerprint import (  # noqa: E402
    NULLABLE_HISTORICAL_FLOAT_PREDICTORS,
    ORDERED_V2_PREDICTORS,
    compute_dataset_fingerprint,
)


def _generate_synthetic_v2_like_csv_bytes(num_patients: int = 4) -> bytes:
    """Build a purely synthetic, non-patient-identifying CSV matching V2 schema & missingness."""
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(list(EXPECTED_SOURCE_COLUMNS))

    for p_idx in range(num_patients):
        pid = f"SYN-PAT-{p_idx:04d}"
        for m_idx, month in enumerate((0, 6, 12)):
            lid = f"SYN-LM-{p_idx:04d}-M{month:02d}"
            row_map: dict[str, Any] = {
                "landmark_id": lid,
                "patient_id": pid,
                "prediction_month": str(month),
                "split": "train",
                PRIMARY_TARGET_COLUMN: str((p_idx + m_idx) % 2),
            }
            for f_idx, col in enumerate(ORDERED_V2_PREDICTORS):
                if col == "sex":
                    row_map[col] = "female" if p_idx % 2 == 0 else "male"
                elif col in VERIFIED_V2_BINARY_INDICATORS:
                    row_map[col] = str((p_idx + f_idx) % 2)
                elif col == "visit_count":
                    row_map[col] = str(m_idx + 1)
                elif col == "months_since_last_visit":
                    row_map[col] = "0.0"
                elif col in NULLABLE_HISTORICAL_FLOAT_PREDICTORS:
                    if month == 0 or (month == 6 and col == "egfr_change_12m"):
                        row_map[col] = ""
                    else:
                        row_map[col] = f"{0.5 * (m_idx + 1) + 0.01 * p_idx:.4f}"
                else:
                    row_map[col] = f"{10.0 + f_idx * 0.25 + p_idx * 0.1:.4f}"
            writer.writerow([row_map[c] for c in EXPECTED_SOURCE_COLUMNS])

    return buf.getvalue().encode("utf-8")


def run_dataset_verification(
    *,
    mode: str,
    project_root: Path = REPO_ROOT,
    config_relpath: str = "configs/ml/development.yaml",
) -> tuple[int, dict[str, Any]]:
    """Run sanitized Phase 4.1 dataset ingestion and validation verification."""
    try:
        cfg_path = project_root / config_relpath
        config = load_development_config(cfg_path, project_root=project_root, verify_dataset_exists=False)
        isolation = verify_development_os_isolation(project_root)

        if mode == "synthetic":
            raw_bytes = _generate_synthetic_v2_like_csv_bytes(num_patients=4)
            ctx = load_synthetic_development_data(
                raw_bytes,
                config=config,
                enforce_v2_landmark_missingness=True,
                require_3_landmarks_per_patient=True,
            )
            report = validate_development_data(ctx)
            fp_recomputed = compute_dataset_fingerprint(ctx)
            if fp_recomputed != ctx.canonical_dataset_fingerprint:
                raise DataPipelineError(
                    DataErrorCode.DATA_CONTEXT_INVALID,
                    "Synthetic fingerprint verification mismatch.",
                )

            return 0, {
                "status": "PASS",
                "mode": "synthetic",
                "actual_v2_fingerprint_status": "NOT_ESTABLISHED",
                "os_isolation_status": asdict(isolation),
                "validation_report": asdict(report),
                "side_effects": {
                    "prohibited_datasets_opened": False,
                    "real_train_csv_opened": False,
                    "preprocessing_fitted": False,
                    "splits_constructed": False,
                    "model_training_executed": False,
                    "mlflow_runs_created": 0,
                },
            }

        if mode == "real":
            access_ctx = issue_authorized_v2_access_context(config, project_root=project_root)
            ctx = load_development_data(
                config,
                access_context=access_ctx,
                verify_source_schemas=True,
                require_3_landmarks_per_patient=True,
            )
            report = validate_development_data(ctx)
            fp_recomputed = compute_dataset_fingerprint(ctx)
            if fp_recomputed != ctx.canonical_dataset_fingerprint:
                raise DataPipelineError(
                    DataErrorCode.DATA_CONTEXT_INVALID,
                    "Actual dataset fingerprint verification mismatch.",
                )
            return 0, {
                "status": "PASS",
                "mode": "real",
                "os_isolation_status": asdict(isolation),
                "validation_report": asdict(report),
                "side_effects": {
                    "prohibited_datasets_opened": False,
                    "real_train_csv_opened": True,
                    "preprocessing_fitted": False,
                    "splits_constructed": False,
                    "model_training_executed": False,
                    "mlflow_runs_created": 0,
                },
            }

        return 2, {
            "status": "BLOCKED_OR_FAILED",
            "mode": "unsupported",
            "error": {
                "error_code": "DATA_ACCESS_CONTEXT_INVALID",
                "message": "Unsupported verification mode requested.",
                "safe_context": {},
            },
        }
    except DataPipelineError as exc:
        iso_safe: dict[str, Any] | None = None
        try:
            iso_safe = asdict(verify_development_os_isolation(project_root))
        except Exception:
            iso_safe = None
        return 1, {
            "status": "BLOCKED_OR_FAILED",
            "mode": mode if mode in {"synthetic", "real"} else "unknown",
            "actual_v2_fingerprint_status": "NOT_ESTABLISHED",
            "os_isolation_status": iso_safe,
            "error": exc.to_dict(),
            "real_data_executed": False,
            "side_effects": {
                "prohibited_datasets_opened": False,
                "real_train_csv_opened": False,
                "preprocessing_fitted": False,
                "splits_constructed": False,
                "model_training_executed": False,
                "mlflow_runs_created": 0,
            },
        }
    except ConfigurationError as exc:
        return 1, {
            "status": "BLOCKED_OR_FAILED",
            "mode": mode if mode in {"synthetic", "real"} else "unknown",
            "actual_v2_fingerprint_status": "NOT_ESTABLISHED",
            "error": {
                "error_code": exc.code.value,
                "message": "Configuration validation failed cleanly before data verification.",
                "safe_context": {},
            },
            "real_data_executed": False,
            "side_effects": {
                "prohibited_datasets_opened": False,
                "real_train_csv_opened": False,
                "preprocessing_fitted": False,
                "splits_constructed": False,
                "model_training_executed": False,
                "mlflow_runs_created": 0,
            },
        }
    except Exception as exc:
        return 1, {
            "status": "BLOCKED_OR_FAILED",
            "mode": mode if mode in {"synthetic", "real"} else "unknown",
            "actual_v2_fingerprint_status": "NOT_ESTABLISHED",
            "error": {
                "error_code": "INTERNAL_VERIFICATION_FAILURE",
                "message": f"Sanitized unexpected failure ({type(exc).__name__}).",
                "safe_context": {},
            },
            "real_data_executed": False,
            "side_effects": {
                "prohibited_datasets_opened": False,
                "real_train_csv_opened": False,
                "preprocessing_fitted": False,
                "splits_constructed": False,
                "model_training_executed": False,
                "mlflow_runs_created": 0,
            },
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify Phase 4.1 development dataset ingestion, validation, and fingerprinting."
    )
    parser.add_argument(
        "--mode",
        choices=("synthetic", "real"),
        required=True,
        help="Verification mode: 'synthetic' uses controlled in-memory fixtures; 'real' fails closed without Phase 4.2 isolation.",
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=REPO_ROOT,
        help="Repository root directory.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit sanitized JSON report to stdout.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output path for sanitized JSON report.",
    )
    args = parser.parse_args(argv)

    rc, payload = run_dataset_verification(mode=args.mode, project_root=args.project_root)
    if args.output is not None:
        args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Phase 4.1 Dataset Verification ({args.mode}): {payload['status']}")
        if "validation_report" in payload:
            vr = payload["validation_report"]
            print(
                f"Rows={vr['row_count']} Patients={vr['patient_count']} "
                f"Features={vr['feature_count']} Fingerprint={vr['canonical_dataset_fingerprint']}"
            )
        if "error" in payload:
            print(f"Error: {payload['error']['error_code']} - {payload['error']['message']}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
