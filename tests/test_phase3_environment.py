"""Phase 3 tests for dependency availability, lockfiles, and verification script."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

from scripts.verify_ml_environment import run_verification

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_python_version_is_311() -> None:
    assert sys.version_info.major == 3
    assert sys.version_info.minor == 11


def test_required_packages_importable_and_no_model_fitting() -> None:
    for mod_name in (
        "numpy",
        "pandas",
        "scipy",
        "sklearn",
        "xgboost",
        "joblib",
        "pydantic",
        "yaml",
        "mlflow",
        "pytest",
    ):
        mod = importlib.import_module(mod_name)
        assert mod is not None

    import xgboost as xgb
    from sklearn.dummy import DummyClassifier
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedGroupKFold

    # Verify API signatures / instantiation without fitting
    assert StratifiedGroupKFold(n_splits=5).n_splits == 5
    assert DummyClassifier(strategy="prior").strategy == "prior"
    assert LogisticRegression(C=1.0, solver="liblinear", max_iter=2000).solver == "liblinear"
    assert RandomForestClassifier(n_estimators=100, bootstrap=True, n_jobs=1).bootstrap is True
    assert xgb.XGBClassifier(device="cpu", tree_method="hist", n_jobs=1).get_params()["device"] == "cpu"


def test_dependency_specifications_and_lockfiles_exist_and_sanitized() -> None:
    for fname in (
        "requirements.in",
        "requirements-dev.in",
        "requirements-lock.txt",
        "requirements-dev-lock.txt",
    ):
        p = REPO_ROOT / fname
        assert p.is_file(), f"Missing {fname}"
        text = p.read_text(encoding="utf-8")
        assert "E:\\" not in text and "C:\\" not in text
        assert "--editable" not in text
        assert "@" not in text or "sha256:" in text

    dev_lock = (REPO_ROOT / "requirements-dev-lock.txt").read_text(encoding="utf-8")
    for pkg in ("numpy==", "pandas==", "scipy==", "scikit-learn==", "xgboost==", "joblib==", "pydantic==", "PyYAML==", "mlflow==", "pytest=="):
        assert pkg in dev_lock
        assert "--hash=sha256:" in dev_lock


def test_verify_ml_environment_script_passes_on_synthetic_root(tmp_path: Path) -> None:
    # Copy development.yaml into synthetic root without touching real data/
    cfg_dst = tmp_path / "configs" / "ml" / "development.yaml"
    cfg_dst.parent.mkdir(parents=True)
    cfg_dst.write_text(
        (REPO_ROOT / "configs" / "ml" / "development.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    rc, report = run_verification(project_root=tmp_path, verify_dataset_exists=False)
    assert rc == 0
    assert report["status"] == "PASS"
    assert report["side_effects"]["model_training_executed"] is False
    assert report["side_effects"]["mlflow_runs_created"] == 0
    assert report["side_effects"]["directories_created"] is False
    assert report["path_policy"]["prohibited_datasets_opened"] is False
    # Ensure JSON serializable
    encoded = json.dumps(report)
    assert "password" not in encoded.lower()
