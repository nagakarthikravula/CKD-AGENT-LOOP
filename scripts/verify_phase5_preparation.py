"""CLI entrypoint for Phase 5 grouped CV and preprocessing preparation verification (M1-A11)."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from ml.data_errors import DataErrorCode, DataPipelineError  # noqa: E402
from ml.phase5_preparation import (  # noqa: E402
    verify_phase5_preparation,
    verify_phase5_preparation_on_context,
)
from ml.research_dataset import init_access_telemetry, load_synthetic_research_test_dataset  # noqa: E402
from scripts.verify_development_dataset import _generate_synthetic_v2_like_csv_bytes  # noqa: E402


def run_cli(argv: list[str] | None = None) -> tuple[int, dict[str, Any]]:
    parser = argparse.ArgumentParser(description="Phase 5 grouped CV & preprocessing verification CLI.")
    parser.add_argument("--mode", choices=("synthetic-test", "actual-phase5"), required=True)
    parser.add_argument("--enable-research-mode", action="store_true", default=False)
    parser.add_argument("--authorize-actual-training-data", action="store_true", default=False)
    parser.add_argument("--authorization-reference", type=str, default=None)
    args = parser.parse_args(argv)

    telemetry = init_access_telemetry()
    try:
        if not args.enable_research_mode:
            raise DataPipelineError(
                DataErrorCode.DATA_ACCESS_DENIED,
                "Phase 5 research verification is disabled by default (--enable-research-mode required).",
            )

        if args.mode == "synthetic-test":
            with tempfile.TemporaryDirectory(prefix="ckd_p5_syn_") as tmp:
                tmp_root = Path(tmp)
                (tmp_root / "configs" / "ml").mkdir(parents=True)
                (tmp_root / "data" / "schema").mkdir(parents=True)
                (tmp_root / "data" / "datasets").mkdir(parents=True)
                shutil.copy2(REPO_ROOT / "configs" / "ml" / "development.yaml", tmp_root / "configs" / "ml" / "development.yaml")
                for fn in ("feature_schema.json", "feature_dictionary.csv", "target_schema.json"):
                    shutil.copy2(REPO_ROOT / "data" / "schema" / fn, tmp_root / "data" / "schema" / fn)
                raw = _generate_synthetic_v2_like_csv_bytes(num_patients=20)
                sha = hashlib.sha256(raw).hexdigest()
                (tmp_root / "data" / "datasets" / "train.csv").write_bytes(raw)
                ctx = load_synthetic_research_test_dataset(
                    disposable_project_root=tmp_root,
                    expected_raw_sha256=sha,
                    research_mode_enabled=True,
                    synthetic_test_authorized=True,
                    authorization_reference="PHASE5_SYNTHETIC_CLI",
                )
                prep = verify_phase5_preparation_on_context(ctx)
                return 0, {
                    "status": "PASS",
                    "mode": "synthetic-test",
                    "actual_train_csv_opened": False,
                    "actual_dataset_access_state": "SYNTHETIC_FIXTURE_ONLY_NO_ACTUAL_ACCESS",
                    "phase5_preparation": prep,
                }

        res = verify_phase5_preparation(
            research_mode_enabled=args.enable_research_mode,
            actual_data_authorized=args.authorize_actual_training_data,
            authorization_reference=args.authorization_reference,
            verify_reproducibility=True,
            access_telemetry=telemetry,
        )
        return 0, {"mode": "actual-phase5", **res}
    except DataPipelineError as exc:
        if args.mode == "synthetic-test":
            telemetry = init_access_telemetry()
        return 1, {"status": "BLOCKED_OR_FAILED", "mode": args.mode, **telemetry, "error": exc.to_dict()}


def main(argv: list[str] | None = None) -> int:
    rc, payload = run_cli(argv)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
