"""Research-only V2 training dataset verification CLI (M1-A10-FINAL).

Disabled by default (`--enable-research-mode` required).
Actual training dataset execution additionally requires BOTH
`--authorize-actual-training-data` and `--authorization-reference <REF>`.
Emits sanitized aggregate JSON only (zero raw patient identifiers or rows).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ml.config import EXPECTED_RAW_TRAIN_SHA256  # noqa: E402
from ml.data_errors import DataErrorCode, DataPipelineError  # noqa: E402
from ml.research_dataset import (  # noqa: E402
    EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
    EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
    RESEARCH_DATASET_SCOPE,
    init_access_telemetry,
    load_research_development_dataset,
    load_synthetic_research_test_dataset,
    verify_research_reproducibility,
)
from scripts.verify_development_dataset import _generate_synthetic_v2_like_csv_bytes  # noqa: E402


def run_cli(argv: list[str] | None = None) -> tuple[int, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Research-only V2 training dataset verification CLI.")
    parser.add_argument(
        "--mode",
        choices=("synthetic-test", "actual-research"),
        required=True,
        help="Verification track: disposable synthetic-test or explicitly authorized actual-research.",
    )
    parser.add_argument("--enable-research-mode", action="store_true", default=False)
    parser.add_argument("--authorize-actual-training-data", action="store_true", default=False)
    parser.add_argument("--authorization-reference", type=str, default=None)
    parser.add_argument("--verify-reproducibility", action="store_true", default=True)
    args = parser.parse_args(argv)

    telemetry = init_access_telemetry()
    try:
        if not args.enable_research_mode:
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Research verification mode is disabled by default (--enable-research-mode required).",
            )

        if args.mode == "synthetic-test":
            with tempfile.TemporaryDirectory(prefix="ckd_research_syn_") as tmp:
                tmp_root = Path(tmp)
                (tmp_root / "configs" / "ml").mkdir(parents=True)
                (tmp_root / "data" / "schema").mkdir(parents=True)
                (tmp_root / "data" / "datasets").mkdir(parents=True)
                shutil.copy2(REPO_ROOT / "configs" / "ml" / "development.yaml", tmp_root / "configs" / "ml" / "development.yaml")
                for fn in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
                    shutil.copy2(REPO_ROOT / "data" / "schema" / fn, tmp_root / "data" / "schema" / fn)

                raw_bytes = _generate_synthetic_v2_like_csv_bytes(num_patients=4)
                import hashlib
                syn_sha = hashlib.sha256(raw_bytes).hexdigest()
                (tmp_root / "data" / "datasets" / "train.csv").write_bytes(raw_bytes)

                syn_telem = init_access_telemetry()
                ctx1 = load_synthetic_research_test_dataset(
                    disposable_project_root=tmp_root,
                    expected_raw_sha256=syn_sha,
                    research_mode_enabled=True,
                    synthetic_test_authorized=True,
                    authorization_reference="SYNTHETIC_CLI_TEST",
                    verification_pass_label="SYNTHETIC_TEST_PASS_1",
                    access_telemetry=syn_telem,
                )
                ctx2 = load_synthetic_research_test_dataset(
                    disposable_project_root=tmp_root,
                    expected_raw_sha256=syn_sha,
                    research_mode_enabled=True,
                    synthetic_test_authorized=True,
                    authorization_reference="SYNTHETIC_CLI_TEST",
                    verification_pass_label="SYNTHETIC_TEST_PASS_2",
                )
                repro = verify_research_reproducibility(ctx1, ctx2)
                return 0, {
                    "status": "PASS",
                    "mode": "synthetic-test",
                    "actual_train_csv_opened": False,
                    "actual_dataset_access_state": "SYNTHETIC_FIXTURE_ONLY_NO_ACTUAL_ACCESS",
                    "synthetic_fixture_access_state": syn_telem["actual_dataset_access_state"],
                    "validation_report": asdict(ctx1.validation_report),
                    "reproducibility": repro,
                    "side_effects": {
                        "preprocessing_fitted": False,
                        "models_trained": False,
                        "mlflow_activated": False,
                    },
                }

        # Actual V2 research mode — fails closed unless explicitly authorized
        ctx1 = load_research_development_dataset(
            project_root=REPO_ROOT,
            research_mode_enabled=args.enable_research_mode,
            actual_data_authorized=args.authorize_actual_training_data,
            authorization_reference=args.authorization_reference,
            dataset_scope=RESEARCH_DATASET_SCOPE,
            expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
            expected_size_bytes=EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
            expected_canonical_fingerprint=EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
            verification_pass_label="RESEARCH_PASS_1",
            verify_source_schemas=True,
            access_telemetry=telemetry,
        )
        ctx2 = load_research_development_dataset(
            project_root=REPO_ROOT,
            research_mode_enabled=args.enable_research_mode,
            actual_data_authorized=args.authorize_actual_training_data,
            authorization_reference=args.authorization_reference,
            dataset_scope=RESEARCH_DATASET_SCOPE,
            expected_raw_sha256=EXPECTED_RAW_TRAIN_SHA256,
            expected_size_bytes=EXPECTED_ACTUAL_TRAIN_SIZE_BYTES,
            expected_canonical_fingerprint=EXPECTED_ACCEPTED_CANONICAL_FINGERPRINT,
            verification_pass_label="RESEARCH_PASS_2",
            verify_source_schemas=True,
            access_telemetry=telemetry,
        )
        repro = verify_research_reproducibility(ctx1, ctx2)
        return 0, {
            "status": "PASS",
            "mode": "actual-research",
            **telemetry,
            "validation_report": asdict(ctx1.validation_report),
            "reproducibility": repro,
            "side_effects": {
                "validation_or_restricted_opened": False,
                "preprocessing_fitted": False,
                "models_trained": False,
                "mlflow_activated": False,
                "source_bytes_modified": False,
            },
        }
    except DataPipelineError as exc:
        if args.mode == "synthetic-test":
            telemetry = init_access_telemetry()
        return 1, {
            "status": "BLOCKED_OR_FAILED",
            "mode": args.mode,
            **telemetry,
            "error": exc.to_dict(),
        }
    except Exception as exc:
        return 1, {
            "status": "BLOCKED_OR_FAILED",
            "mode": args.mode,
            "actual_dataset_access_state": "ACCESS_STATE_UNKNOWN",
            "actual_train_csv_opened": telemetry.get("actual_train_csv_opened", False),
            "actual_dataset_access_attempted": telemetry.get("actual_dataset_access_attempted", False),
            "actual_dataset_bytes_read": telemetry.get("actual_dataset_bytes_read", False),
            "post_read_validation_failed": telemetry.get("post_read_validation_failed", False),
            "error": {
                "error_code": "INTERNAL_VERIFICATION_FAILURE",
                "message": f"Unexpected verification error ({type(exc).__name__}).",
                "safe_context": {},
            },
        }


def main(argv: list[str] | None = None) -> int:
    rc, payload = run_cli(argv)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
