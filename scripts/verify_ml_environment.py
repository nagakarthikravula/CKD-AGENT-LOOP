"""Member 1 Phase 3 ML environment and configuration verification utility.

Documented command from repository root:
    .venv\\Scripts\\python.exe scripts/verify_ml_environment.py
    .venv\\Scripts\\python.exe scripts/verify_ml_environment.py --json

Strict scope guarantees:
- Does NOT train models or fit preprocessing objects.
- Does NOT construct patient-level CV splits.
- Does NOT open, parse, or hash prohibited validation/restricted datasets.
- Does NOT connect to MLflow servers or create tracking runs/artifacts.
- Does NOT install packages or create output directories during verification.
"""

from __future__ import annotations

import argparse
import importlib
import json
import platform
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


REQUIRED_PACKAGES: tuple[tuple[str, str], ...] = (
    ("numpy", "numpy"),
    ("pandas", "pandas"),
    ("scipy", "scipy"),
    ("scikit-learn", "sklearn"),
    ("xgboost", "xgboost"),
    ("joblib", "joblib"),
    ("pydantic", "pydantic"),
    ("PyYAML", "yaml"),
    ("mlflow", "mlflow"),
    ("pytest", "pytest"),
)


def _check_python_version() -> dict[str, Any]:
    ver = sys.version_info
    is_311 = ver.major == 3 and ver.minor == 11
    return {
        "python_version": platform.python_version(),
        "expected_major_minor": "3.11",
        "compatible": is_311,
        "executable_name": Path(sys.executable).name,
    }


def _check_imports_and_apis() -> tuple[bool, dict[str, Any]]:
    package_results: dict[str, Any] = {}
    all_ok = True

    for dist_name, import_name in REQUIRED_PACKAGES:
        try:
            mod = importlib.import_module(import_name)
            version = getattr(mod, "__version__", "unknown")
            package_results[dist_name] = {
                "import_name": import_name,
                "importable": True,
                "version": str(version),
            }
        except Exception as exc:  # pragma: no cover - defensive failure path
            all_ok = False
            package_results[dist_name] = {
                "import_name": import_name,
                "importable": False,
                "version": None,
                "error": f"{exc.__class__.__name__}: {exc}",
            }

    api_checks: dict[str, bool] = {}
    if package_results.get("scikit-learn", {}).get("importable"):
        try:
            from sklearn.compose import ColumnTransformer  # noqa: F401
            from sklearn.dummy import DummyClassifier  # noqa: F401
            from sklearn.ensemble import RandomForestClassifier  # noqa: F401
            from sklearn.impute import SimpleImputer  # noqa: F401
            from sklearn.linear_model import LogisticRegression  # noqa: F401
            from sklearn.metrics import (  # noqa: F401
                accuracy_score,
                average_precision_score,
                balanced_accuracy_score,
                brier_score_loss,
                confusion_matrix,
                f1_score,
                precision_score,
                recall_score,
                roc_auc_score,
            )
            from sklearn.model_selection import StratifiedGroupKFold  # noqa: F401
            from sklearn.pipeline import Pipeline  # noqa: F401
            from sklearn.preprocessing import OneHotEncoder, StandardScaler  # noqa: F401

            api_checks["sklearn_required_apis"] = True
        except Exception:
            api_checks["sklearn_required_apis"] = False
            all_ok = False
    else:
        api_checks["sklearn_required_apis"] = False

    if package_results.get("xgboost", {}).get("importable"):
        try:
            import xgboost as xgb

            api_checks["xgboost_XGBClassifier"] = hasattr(xgb, "XGBClassifier")
            if not api_checks["xgboost_XGBClassifier"]:
                all_ok = False
        except Exception:
            api_checks["xgboost_XGBClassifier"] = False
            all_ok = False
    else:
        api_checks["xgboost_XGBClassifier"] = False

    if package_results.get("pydantic", {}).get("importable"):
        try:
            import pydantic

            api_checks["pydantic_v2"] = str(pydantic.__version__).startswith("2.")
            if not api_checks["pydantic_v2"]:
                all_ok = False
        except Exception:
            api_checks["pydantic_v2"] = False
            all_ok = False
    else:
        api_checks["pydantic_v2"] = False

    if package_results.get("PyYAML", {}).get("importable"):
        import yaml

        api_checks["pyyaml_safe_load"] = hasattr(yaml, "safe_load")
    else:
        api_checks["pyyaml_safe_load"] = False

    if package_results.get("joblib", {}).get("importable"):
        import joblib

        api_checks["joblib_dump_load"] = hasattr(joblib, "dump") and hasattr(joblib, "load")
    else:
        api_checks["joblib_dump_load"] = False

    if package_results.get("mlflow", {}).get("importable"):
        import mlflow

        api_checks["mlflow_tracking_apis_no_connect"] = all(
            hasattr(mlflow, attr) for attr in ("start_run", "set_tracking_uri", "set_experiment")
        )
    else:
        api_checks["mlflow_tracking_apis_no_connect"] = False

    return all_ok, {"packages": package_results, "api_availability": api_checks}


def run_verification(
    *,
    project_root: Path,
    config_relpath: str = "configs/ml/development.yaml",
    verify_dataset_exists: bool = False,
) -> tuple[int, dict[str, Any]]:
    """Run non-invasive Phase 3 environment and configuration verification."""
    py_info = _check_python_version()
    imports_ok, import_report = _check_imports_and_apis()

    config_path = project_root / config_relpath
    config_ok = False
    config_summary: dict[str, Any] = {}
    config_error: dict[str, Any] | None = None
    path_policy_ok = False

    try:
        from ml.config import (
            ConfigurationError,
            load_development_config,
            resolve_artifact_root_path,
            resolve_development_dataset_path,
        )

        cfg = load_development_config(
            config_path,
            project_root=project_root,
            verify_dataset_exists=verify_dataset_exists,
        )
        resolve_development_dataset_path(
            cfg.dataset_identity.development_relative_path,
            project_root=project_root,
            must_exist=verify_dataset_exists,
        )
        resolve_artifact_root_path(
            cfg.artifacts.local_root,
            project_root=project_root,
        )
        config_ok = True
        path_policy_ok = True
        config_summary = {
            "config_id": cfg.config_identity.config_id,
            "config_version": cfg.config_identity.config_version,
            "operation_scope": cfg.execution_policy.operation_scope,
            "training_execution_enabled": cfg.execution_policy.training_execution_enabled,
            "dataset_version": cfg.dataset_identity.dataset_version,
            "development_relative_path": cfg.dataset_identity.development_relative_path,
            "eligible_predictor_count": len(cfg.feature_target_policy.eligible_predictors),
            "primary_target": cfg.feature_target_policy.primary_target,
            "evaluation_protocol_version": cfg.cross_validation.evaluation_protocol_version,
            "training_pipeline_protocol_version": cfg.cross_validation.training_pipeline_protocol_version,
            "model_families": sorted(cfg.model_search_domains.models.keys()),
            "tracking_state": cfg.tracking.tracking_state,
            "tracking_active": cfg.tracking.active,
        }
    except Exception as exc:
        if hasattr(exc, "to_dict"):
            config_error = exc.to_dict()  # type: ignore[assignment]
        else:
            config_error = {
                "error_code": "UNEXPECTED_ERROR",
                "message": f"{exc.__class__.__name__}: {exc}",
            }

    overall_ok = py_info["compatible"] and imports_ok and config_ok and path_policy_ok
    payload = {
        "status": "PASS" if overall_ok else "FAIL",
        "python": py_info,
        "dependencies": import_report,
        "configuration": {
            "valid": config_ok,
            "config_relative_path": config_relpath,
            "summary": config_summary,
            "error": config_error,
        },
        "path_policy": {
            "valid": path_policy_ok,
            "dataset_existence_checked": verify_dataset_exists,
            "prohibited_datasets_opened": False,
        },
        "side_effects": {
            "model_training_executed": False,
            "mlflow_runs_created": 0,
            "directories_created": False,
        },
    }
    return (0 if overall_ok else 1), payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify Member 1 Phase 3 ML environment and development configuration."
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=REPO_ROOT,
        help="Repository root directory (defaults to parent of scripts/).",
    )
    parser.add_argument(
        "--config",
        type=str,
        default="configs/ml/development.yaml",
        help="Relative path to development configuration YAML.",
    )
    parser.add_argument(
        "--verify-dataset-exists",
        action="store_true",
        help="Verify that the authorized development dataset file exists without opening it.",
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
        help="Optional path to write the sanitized JSON report.",
    )
    args = parser.parse_args(argv)

    exit_code, report = run_verification(
        project_root=args.project_root,
        config_relpath=args.config,
        verify_dataset_exists=args.verify_dataset_exists,
    )
    if args.output is not None:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Phase 3 Environment Verification: {report['status']}")
        print(f"Python: {report['python']['python_version']} (compatible={report['python']['compatible']})")
        print(f"Config Valid: {report['configuration']['valid']} | Path Policy Valid: {report['path_policy']['valid']}")
        for pkg, info in report["dependencies"]["packages"].items():
            print(f"  - {pkg}: importable={info['importable']} version={info['version']}")
        if report["configuration"]["error"]:
            print(f"Config Error: {report['configuration']['error']}")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
