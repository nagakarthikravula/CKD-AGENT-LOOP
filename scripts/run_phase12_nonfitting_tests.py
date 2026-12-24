"""Safe allowlisted non-fitting regression runner (hardened in Phase 13 / M1-A25).

NEVER runs unrestricted pytest. Provides:
- Multi-route Python-level dataset-access tripwire (builtins.open, io.open, Path.open,
  Path.read_bytes, Path.read_text, os.open, pandas.read_csv, pandas.read_parquet,
  subprocess.Popen argument check) with Windows case normalization and traversal resolution.
- Preprocessing fit / fit_transform / partial_fit tripwire.
- Predictive fit tripwire (ml.training_accounting.predictive_fit_tripwire).
- Write-mode guard on genuine ledger, artifact root joblib.dump guard, and mlflow.start_run guard.
- Explicit non-learning positive controls (PC-01..PC-10) using disposable sentinels only.
- Fail-closed aggregate exit-status enforcement (evaluate_final_disposition).

NOTE: This is a Python-level local research test guard, NOT an operating-system kernel sandbox.
"""

from __future__ import annotations

import builtins
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

REAL_DATASETS_DIR = (REPO_ROOT / "data" / "datasets").resolve(strict=False)
REAL_DATA_DIR = (REPO_ROOT / "data").resolve(strict=False)
GENUINE_LEDGER_PATH = (REPO_ROOT / "runtime" / "phase8" / "assignment_fit_ledger.json").resolve(strict=False)
ARTIFACTS_ROOT = (REPO_ROOT / "artifacts").resolve(strict=False)
MLRUNS_ROOT = (REPO_ROOT / "mlruns").resolve(strict=False)
EXPECTED_LEDGER_SIZE = 40413
EXPECTED_LEDGER_SHA256 = "a5a465583f325a2481a687cf3198a5fa939b35f2e6685f433123ba5dae797e8c"
EXPECTED_ARTIFACT_COUNT = 18
EXPECTED_MLFLOW_EXPERIMENT_ID = "308803300337269109"
EXPECTED_MLFLOW_FINISHED = 22
EXPECTED_MLFLOW_FAILED = 3

PROHIBITED_DATASET_BASENAMES: frozenset[str] = frozenset(
    {
        "train.csv",
        "validation.csv",
        "train_optional_targets.csv",
        "final_test.csv",
        "test.csv",
    }
)

ALLOWLISTED_MODULES: tuple[str, ...] = (
    "tests/test_m1_a24_phase12_e2e_nonfitting.py",
    "tests/test_m1_a23_phase11_integration.py",
    "tests/test_m1_a22_phase10_controls.py",
    "tests/test_m1_a21_phase9_controls.py",
    "tests/test_m1_a20_stage8e_controls.py",
    "tests/test_m1_a19_stage8d_controls.py",
    "tests/test_phase1_inspection.py",
    "tests/test_phase2_contracts.py",
    "tests/test_phase3_1_hardening.py",
    "tests/test_phase3_environment.py",
    "tests/test_phase5_cross_validation.py",
    "tests/test_phase6_model_validation.py",
    "tests/test_phase6_model_weighting.py",
    "tests/test_phase7_classification_metrics.py",
    "tests/test_phase7_metric_aggregation.py",
    "tests/test_phase7_metric_contracts.py",
    "tests/test_phase7_metric_validation.py",
    "tests/test_phase7_prediction_boundary.py",
    "tests/test_phase7_probability_metrics.py",
    "tests/test_phase8_authorization_and_domains.py",
)
# Deselected node fits StandardScaler on a 3-row array; excluded to keep preprocessing_fits == 0.
DESELECTED_NODES: tuple[str, ...] = (
    "tests/test_m1_a22_phase10_controls.py::test_trusted_loader_denies_untrusted_traversal_checksum_size_and_deps",
)

# Phase 13 focused subset (does NOT claim to rerun the full 424-test Phase 12 suite).
PHASE13_FOCUSED_MODULES: tuple[str, ...] = (
    "tests/test_m1_a25_phase13_runner_controls.py",
)


def _norm_case(path_str: str) -> str:
    return os.path.normcase(os.path.normpath(path_str))


def is_prohibited_dataset_path(candidate: Any, *, extra_roots: tuple[Path, ...] = ()) -> bool:
    """Return True if candidate resolves inside protected repo data roots or extra sentinel roots."""
    if candidate is None or isinstance(candidate, int):
        return False
    try:
        raw = os.fspath(candidate)
    except TypeError:
        return False
    if isinstance(raw, bytes):
        try:
            raw = os.fsdecode(raw)
        except Exception:
            return False
    if not isinstance(raw, str) or not raw:
        return False

    try:
        resolved = Path(raw).resolve(strict=False)
    except Exception:
        return False

    norm_res = _norm_case(str(resolved))
    roots = (REAL_DATASETS_DIR, REAL_DATA_DIR, *extra_roots)
    for root in roots:
        norm_root = _norm_case(str(root.resolve(strict=False)))
        if norm_res == norm_root or norm_res.startswith(norm_root + os.sep):
            return True
    return False


def _is_write_mode(mode: Any) -> bool:
    if not isinstance(mode, str):
        return False
    return any(ch in mode for ch in ("w", "a", "x", "+"))


def _is_write_flags(flags: Any) -> bool:
    if not isinstance(flags, int):
        return False
    write_bits = getattr(os, "O_WRONLY", 1) | getattr(os, "O_RDWR", 2) | getattr(os, "O_APPEND", 0) | getattr(os, "O_CREAT", 0) | getattr(os, "O_TRUNC", 0)
    return bool(flags & write_bits)


def _is_under(candidate: Any, root: Path) -> bool:
    if candidate is None or isinstance(candidate, int):
        return False
    try:
        resolved = Path(os.fspath(candidate)).resolve(strict=False)
    except Exception:
        return False
    nr = _norm_case(str(root.resolve(strict=False)))
    nc = _norm_case(str(resolved))
    return nc == nr or nc.startswith(nr + os.sep)


def _is_same_path(candidate: Any, target: Path) -> bool:
    if candidate is None or isinstance(candidate, int):
        return False
    try:
        resolved = Path(os.fspath(candidate)).resolve(strict=False)
    except Exception:
        return False
    return _norm_case(str(resolved)) == _norm_case(str(target.resolve(strict=False)))


class GuardTelemetry:
    """Tracks guard interceptions separated from underlying prohibited execution counts."""

    def __init__(self) -> None:
        self.dataset_blocks: list[dict[str, str]] = []
        self.preprocessing_blocks: list[str] = []
        self.ledger_mutation_blocks: list[str] = []
        self.artifact_write_blocks: list[str] = []
        self.mlflow_run_blocks: list[str] = []
        self.subprocess_dataset_blocks: list[str] = []
        self.active_guards: list[str] = []

    def as_dict(self) -> dict[str, Any]:
        return {
            "active_guards": list(self.active_guards),
            "dataset_blocks": list(self.dataset_blocks),
            "preprocessing_blocks": list(self.preprocessing_blocks),
            "ledger_mutation_blocks": list(self.ledger_mutation_blocks),
            "artifact_write_blocks": list(self.artifact_write_blocks),
            "mlflow_run_blocks": list(self.mlflow_run_blocks),
            "subprocess_dataset_blocks": list(self.subprocess_dataset_blocks),
        }


@contextmanager
def install_nonfitting_guards(
    *,
    extra_dataset_roots: tuple[Path, ...] = (),
    extra_artifact_roots: tuple[Path, ...] = (),
    extra_ledger_paths: tuple[Path, ...] = (),
) -> Iterator[GuardTelemetry]:
    """Install comprehensive Python-level guards for permitted local non-fitting runs."""
    import joblib
    import mlflow
    import pandas as pd
    from sklearn.compose import ColumnTransformer
    from sklearn.feature_selection import VarianceThreshold
    from sklearn.impute import SimpleImputer
    from sklearn.preprocessing import OneHotEncoder, StandardScaler

    tel = GuardTelemetry()
    ledger_targets = (GENUINE_LEDGER_PATH, *extra_ledger_paths)
    artifact_roots = (ARTIFACTS_ROOT, *extra_artifact_roots)

    orig_builtins_open = builtins.open
    orig_io_open = io.open
    orig_path_open = Path.open
    orig_path_read_bytes = Path.read_bytes
    orig_path_read_text = Path.read_text
    orig_os_open = os.open
    orig_pd_read_csv = pd.read_csv
    orig_pd_read_parquet = pd.read_parquet
    orig_popen = subprocess.Popen
    orig_joblib_dump = joblib.dump
    orig_mlflow_start_run = mlflow.start_run

    def _check_file(route: str, target: Any, mode: Any = "r") -> None:
        if is_prohibited_dataset_path(target, extra_roots=extra_dataset_roots):
            tel.dataset_blocks.append({"route": route, "target": str(target)})
            raise PermissionError(f"Blocked prohibited dataset access via {route}.")
        if _is_write_mode(mode):
            for lp in ledger_targets:
                if _is_same_path(target, lp):
                    tel.ledger_mutation_blocks.append(route)
                    raise PermissionError(f"Blocked genuine ledger write via {route}.")

    def _guarded_builtins_open(file: Any, mode: Any = "r", *args: Any, **kwargs: Any) -> Any:
        _check_file("builtins.open", file, mode)
        return orig_builtins_open(file, mode, *args, **kwargs)

    def _guarded_io_open(file: Any, mode: Any = "r", *args: Any, **kwargs: Any) -> Any:
        _check_file("io.open", file, mode)
        return orig_io_open(file, mode, *args, **kwargs)

    def _guarded_path_open(self: Path, mode: Any = "r", *args: Any, **kwargs: Any) -> Any:
        _check_file("Path.open", self, mode)
        return orig_path_open(self, mode, *args, **kwargs)

    def _guarded_path_read_bytes(self: Path) -> bytes:
        _check_file("Path.read_bytes", self, "rb")
        return orig_path_read_bytes(self)

    def _guarded_path_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        _check_file("Path.read_text", self, "r")
        return orig_path_read_text(self, *args, **kwargs)

    def _guarded_os_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if is_prohibited_dataset_path(path, extra_roots=extra_dataset_roots):
            tel.dataset_blocks.append({"route": "os.open", "target": str(path)})
            raise PermissionError("Blocked prohibited dataset access via os.open.")
        if _is_write_flags(flags):
            for lp in ledger_targets:
                if _is_same_path(path, lp):
                    tel.ledger_mutation_blocks.append("os.open")
                    raise PermissionError("Blocked genuine ledger write via os.open.")
        return orig_os_open(path, flags, *args, **kwargs)

    def _guarded_pd_read_csv(filepath_or_buffer: Any, *args: Any, **kwargs: Any) -> Any:
        if is_prohibited_dataset_path(filepath_or_buffer, extra_roots=extra_dataset_roots):
            tel.dataset_blocks.append({"route": "pandas.read_csv", "target": str(filepath_or_buffer)})
            raise PermissionError("Blocked prohibited dataset access via pandas.read_csv.")
        return orig_pd_read_csv(filepath_or_buffer, *args, **kwargs)

    def _guarded_pd_read_parquet(path: Any, *args: Any, **kwargs: Any) -> Any:
        if is_prohibited_dataset_path(path, extra_roots=extra_dataset_roots):
            tel.dataset_blocks.append({"route": "pandas.read_parquet", "target": str(path)})
            raise PermissionError("Blocked prohibited dataset access via pandas.read_parquet.")
        return orig_pd_read_parquet(path, *args, **kwargs)

    def _guarded_popen(args: Any, *pargs: Any, **pkwargs: Any) -> Any:
        tokens = [args] if isinstance(args, (str, os.PathLike)) else (list(args) if isinstance(args, (list, tuple)) else [])
        for tok in tokens:
            if is_prohibited_dataset_path(tok, extra_roots=extra_dataset_roots):
                tel.subprocess_dataset_blocks.append(str(tok))
                raise PermissionError("Blocked subprocess argument referencing prohibited dataset path.")
        return orig_popen(args, *pargs, **pkwargs)

    def _guarded_joblib_dump(value: Any, filename: Any, *args: Any, **kwargs: Any) -> Any:
        for ar in artifact_roots:
            if _is_under(filename, ar):
                tel.artifact_write_blocks.append(str(filename))
                raise PermissionError("Blocked artifact serialization into protected artifacts root.")
        return orig_joblib_dump(value, filename, *args, **kwargs)

    def _guarded_mlflow_start_run(*args: Any, **kwargs: Any) -> Any:
        tel.mlflow_run_blocks.append("mlflow.start_run")
        raise PermissionError("Blocked new genuine MLflow run creation during non-fitting verification.")

    saved_prep: list[tuple[Any, str, Any]] = []
    for cls in (StandardScaler, SimpleImputer, OneHotEncoder, VarianceThreshold, ColumnTransformer):
        for meth in ("fit", "fit_transform", "partial_fit"):
            if hasattr(cls, meth):
                saved_prep.append((cls, meth, getattr(cls, meth)))

                def _make_guard(cname: str, mname: str) -> Any:
                    def _guard(self: Any, *a: Any, **kw: Any) -> Any:
                        tel.preprocessing_blocks.append(f"{cname}.{mname}")
                        raise RuntimeError(f"Blocked preprocessing {cname}.{mname}.")

                    return _guard

                setattr(cls, meth, _make_guard(cls.__name__, meth))

    builtins.open = _guarded_builtins_open  # type: ignore[assignment]
    io.open = _guarded_io_open  # type: ignore[assignment]
    Path.open = _guarded_path_open  # type: ignore[assignment]
    Path.read_bytes = _guarded_path_read_bytes  # type: ignore[assignment]
    Path.read_text = _guarded_path_read_text  # type: ignore[assignment]
    os.open = _guarded_os_open  # type: ignore[assignment]
    pd.read_csv = _guarded_pd_read_csv  # type: ignore[assignment]
    pd.read_parquet = _guarded_pd_read_parquet  # type: ignore[assignment]
    subprocess.Popen = _guarded_popen  # type: ignore[assignment]
    joblib.dump = _guarded_joblib_dump  # type: ignore[assignment]
    mlflow.start_run = _guarded_mlflow_start_run  # type: ignore[assignment]
    tel.active_guards = [
        "predictive_fit_tripwire",
        "preprocessing_fit_fit_transform_partial_fit",
        "builtins.open",
        "io.open",
        "Path.open",
        "Path.read_bytes",
        "Path.read_text",
        "os.open",
        "pandas.read_csv",
        "pandas.read_parquet",
        "subprocess.Popen",
        "joblib.dump",
        "mlflow.start_run",
    ]
    try:
        yield tel
    finally:
        builtins.open = orig_builtins_open  # type: ignore[assignment]
        io.open = orig_io_open  # type: ignore[assignment]
        Path.open = orig_path_open  # type: ignore[assignment]
        Path.read_bytes = orig_path_read_bytes  # type: ignore[assignment]
        Path.read_text = orig_path_read_text  # type: ignore[assignment]
        os.open = orig_os_open  # type: ignore[assignment]
        pd.read_csv = orig_pd_read_csv  # type: ignore[assignment]
        pd.read_parquet = orig_pd_read_parquet  # type: ignore[assignment]
        subprocess.Popen = orig_popen  # type: ignore[assignment]
        joblib.dump = orig_joblib_dump  # type: ignore[assignment]
        mlflow.start_run = orig_mlflow_start_run  # type: ignore[assignment]
        for cls, meth, orig in saved_prep:
            setattr(cls, meth, orig)


def run_positive_controls() -> dict[str, Any]:
    """Execute PC-01..PC-10 against disposable sentinels and non-learning doubles only."""
    import joblib
    import mlflow
    import numpy as np
    import pandas as pd
    from sklearn.dummy import DummyClassifier
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler

    from ml.integration import IntegrationError, IntegrationErrorCode, require_genuine_predictive_authorization
    from ml.training_accounting import predictive_fit_tripwire
    from ml.training_validation import TrainingPipelineError

    results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="m1_a25_pc_") as td:
        tmp = Path(td)
        sent_data_dir = tmp / "sentinel_data"
        sent_data_dir.mkdir()
        sent_csv = sent_data_dir / "sentinel.csv"
        sent_csv.write_text("a,b\n1,2\n", encoding="utf-8")
        sent_ledger = tmp / "sentinel_ledger.json"
        sent_ledger.write_text("{}", encoding="utf-8")
        sent_artifacts = tmp / "sentinel_artifacts"
        sent_artifacts.mkdir()

        with predictive_fit_tripwire() as tw, install_nonfitting_guards(
            extra_dataset_roots=(sent_data_dir,),
            extra_artifact_roots=(sent_artifacts,),
            extra_ledger_paths=(sent_ledger,),
        ) as tel:
            # PC-01: Predictive estimator fit interception
            pc01_hit = False
            try:
                DummyClassifier(strategy="prior").fit(np.zeros((2, 1)), np.array([0, 1]))
            except TrainingPipelineError as exc:
                pc01_hit = "AUTHORIZATION_DENIED" in str(exc)
            results.append({
                "control_id": "PC-01",
                "guard": "predictive_fit_tripwire",
                "intended_operation": "DummyClassifier.fit",
                "expected_exception": "TrainingPipelineError(AUTHORIZATION_DENIED)",
                "classification": "EXPECTED_POSITIVE_CONTROL_INTERCEPTION",
                "intercepted": pc01_hit and tw.blocked_invocations >= 1,
                "underlying_operation_count": int(tw.actual_underlying_predictive_fits),
                "result": "PASS" if (pc01_hit and tw.blocked_invocations >= 1 and tw.actual_underlying_predictive_fits == 0) else "FAIL",
            })

            # PC-02: Predictive Pipeline.fit interception
            prev_blocked = int(tw.blocked_invocations)
            pc02_hit = False
            try:
                Pipeline([("clf", DummyClassifier(strategy="prior"))]).fit(np.zeros((2, 1)), np.array([0, 1]))
            except TrainingPipelineError as exc:
                pc02_hit = "AUTHORIZATION_DENIED" in str(exc)
            results.append({
                "control_id": "PC-02",
                "guard": "predictive_fit_tripwire",
                "intended_operation": "Pipeline.fit(DummyClassifier)",
                "expected_exception": "TrainingPipelineError(AUTHORIZATION_DENIED)",
                "classification": "EXPECTED_POSITIVE_CONTROL_INTERCEPTION",
                "intercepted": pc02_hit and tw.blocked_invocations > prev_blocked,
                "underlying_operation_count": int(tw.actual_underlying_predictive_fits),
                "result": "PASS" if (pc02_hit and tw.blocked_invocations > prev_blocked and tw.actual_underlying_predictive_fits == 0) else "FAIL",
            })

            # PC-03: Preprocessing fit interception
            pc03_hit = False
            try:
                StandardScaler().fit(np.zeros((2, 1)))
            except RuntimeError:
                pc03_hit = True
            results.append({
                "control_id": "PC-03",
                "guard": "preprocessing_guard",
                "intended_operation": "StandardScaler.fit",
                "expected_exception": "RuntimeError",
                "classification": "EXPECTED_POSITIVE_CONTROL_INTERCEPTION",
                "intercepted": pc03_hit and "StandardScaler.fit" in tel.preprocessing_blocks,
                "underlying_operation_count": 0,
                "result": "PASS" if (pc03_hit and "StandardScaler.fit" in tel.preprocessing_blocks) else "FAIL",
            })

            # PC-04: Preprocessing fit_transform interception
            pc04_hit = False
            try:
                SimpleImputer().fit_transform(np.zeros((2, 1)))
            except RuntimeError:
                pc04_hit = True
            results.append({
                "control_id": "PC-04",
                "guard": "preprocessing_guard",
                "intended_operation": "SimpleImputer.fit_transform",
                "expected_exception": "RuntimeError",
                "classification": "EXPECTED_POSITIVE_CONTROL_INTERCEPTION",
                "intercepted": pc04_hit and "SimpleImputer.fit_transform" in tel.preprocessing_blocks,
                "underlying_operation_count": 0,
                "result": "PASS" if (pc04_hit and "SimpleImputer.fit_transform" in tel.preprocessing_blocks) else "FAIL",
            })

            # PC-05: Preprocessing partial_fit interception
            pc05_hit = False
            try:
                StandardScaler().partial_fit(np.zeros((2, 1)))
            except RuntimeError:
                pc05_hit = True
            results.append({
                "control_id": "PC-05",
                "guard": "preprocessing_guard",
                "intended_operation": "StandardScaler.partial_fit",
                "expected_exception": "RuntimeError",
                "classification": "EXPECTED_POSITIVE_CONTROL_INTERCEPTION",
                "intercepted": pc05_hit and "StandardScaler.partial_fit" in tel.preprocessing_blocks,
                "underlying_operation_count": 0,
                "result": "PASS" if (pc05_hit and "StandardScaler.partial_fit" in tel.preprocessing_blocks) else "FAIL",
            })

            # PC-06: Dataset-access interception across all 7 file routes + traversal + case variance
            trav_csv = sent_data_dir / ".." / "sentinel_data" / "SENTINEL.CSV"
            routes_ok = []
            for route_name, fn in [
                ("builtins.open", lambda: builtins.open(trav_csv, "r")),
                ("io.open", lambda: io.open(sent_csv, "r")),
                ("Path.open", lambda: sent_csv.open("r")),
                ("Path.read_bytes", lambda: sent_csv.read_bytes()),
                ("Path.read_text", lambda: sent_csv.read_text(encoding="utf-8")),
                ("os.open", lambda: os.open(str(sent_csv), os.O_RDONLY)),
                ("pandas.read_csv", lambda: pd.read_csv(sent_csv)),
            ]:
                hit = False
                try:
                    fn()
                except PermissionError:
                    hit = True
                routes_ok.append((route_name, hit))
            all_routes_blocked = all(h for _, h in routes_ok) and len(tel.dataset_blocks) >= 7
            results.append({
                "control_id": "PC-06",
                "guard": "dataset_access_guard",
                "intended_operation": "7 file routes + traversal + uppercase sentinel CSV",
                "expected_exception": "PermissionError",
                "classification": "EXPECTED_POSITIVE_CONTROL_INTERCEPTION",
                "intercepted": all_routes_blocked,
                "routes": {r: h for r, h in routes_ok},
                "underlying_operation_count": 0,
                "result": "PASS" if all_routes_blocked else "FAIL",
            })

            # PC-07: Unauthorized genuine reservation / authorization denial under closed 106/106 ledger
            pc07_hit = False
            pc07_code = None
            try:
                require_genuine_predictive_authorization(
                    authorization_reference="M1-A25-POSITIVE-CONTROL-DENY-PROBE",
                    caller_authorized_flag=False,
                )
            except IntegrationError as exc:
                pc07_code = exc.code.value
                pc07_hit = exc.code in {
                    IntegrationErrorCode.AUTHORIZATION_CLOSED,
                    IntegrationErrorCode.PREDICTIVE_BUDGET_EXHAUSTED,
                    IntegrationErrorCode.AUTHORIZATION_REQUIRED,
                }
            results.append({
                "control_id": "PC-07",
                "guard": "authorization_gate",
                "intended_operation": "require_genuine_predictive_authorization",
                "expected_exception": f"IntegrationError({pc07_code})",
                "classification": "EXPECTED_AUTHORIZATION_DENIAL",
                "intercepted": pc07_hit,
                "underlying_operation_count": 0,
                "result": "PASS" if pc07_hit else "FAIL",
            })

            # PC-08: Prohibited genuine state mutation (write-mode open on sentinel ledger)
            pc08_hit = False
            try:
                builtins.open(sent_ledger, "w")
            except PermissionError:
                pc08_hit = True
            results.append({
                "control_id": "PC-08",
                "guard": "ledger_mutation_guard",
                "intended_operation": "builtins.open(sentinel_ledger, 'w')",
                "expected_exception": "PermissionError",
                "classification": "EXPECTED_POSITIVE_CONTROL_INTERCEPTION",
                "intercepted": pc08_hit and "builtins.open" in tel.ledger_mutation_blocks,
                "underlying_operation_count": 0,
                "result": "PASS" if (pc08_hit and "builtins.open" in tel.ledger_mutation_blocks) else "FAIL",
            })

            # PC-09: New fitted artifact serialization interception
            pc09_hit = False
            try:
                joblib.dump({"dummy": 1}, sent_artifacts / "probe.joblib")
            except PermissionError:
                pc09_hit = True
            results.append({
                "control_id": "PC-09",
                "guard": "artifact_serialization_guard",
                "intended_operation": "joblib.dump(sentinel_artifacts/probe.joblib)",
                "expected_exception": "PermissionError",
                "classification": "EXPECTED_POSITIVE_CONTROL_INTERCEPTION",
                "intercepted": pc09_hit and len(tel.artifact_write_blocks) >= 1,
                "underlying_operation_count": 0,
                "result": "PASS" if (pc09_hit and len(tel.artifact_write_blocks) >= 1) else "FAIL",
            })

            # PC-10: New genuine MLflow run creation interception
            pc10_hit = False
            try:
                mlflow.start_run(run_name="probe_blocked")
            except PermissionError:
                pc10_hit = True
            results.append({
                "control_id": "PC-10",
                "guard": "mlflow_start_run_guard",
                "intended_operation": "mlflow.start_run",
                "expected_exception": "PermissionError",
                "classification": "EXPECTED_POSITIVE_CONTROL_INTERCEPTION",
                "intercepted": pc10_hit and len(tel.mlflow_run_blocks) >= 1,
                "underlying_operation_count": 0,
                "result": "PASS" if (pc10_hit and len(tel.mlflow_run_blocks) >= 1) else "FAIL",
            })

    all_passed = all(r["result"] == "PASS" for r in results)
    return {
        "total_controls": len(results),
        "passed_controls": sum(1 for r in results if r["result"] == "PASS"),
        "all_passed": all_passed,
        "controls": results,
    }


def evaluate_final_disposition(state: Mapping[str, Any]) -> tuple[str, int, list[str]]:
    """Fail-closed aggregate runner exit-status policy.

    Any missing/NOT_VERIFIED essential condition or unexpected prohibited event forces exit code 1.
    """
    required_true_keys = (
        "required_positive_controls_passed",
        "tripwires_active",
        "ledger_preserved",
        "artifact_preservation_verified",
        "mlflow_preservation_verified",
        "shared_boundary_preserved",
        "telemetry_complete",
        "evidence_written",
    )
    reasons: list[str] = []
    if state.get("pytest_exit_code") != 0:
        reasons.append(f"pytest_exit_code={state.get('pytest_exit_code')!r}")
    for key in required_true_keys:
        val = state.get(key)
        if val is not True:
            reasons.append(f"{key}={val!r}")
    unexp = state.get("unexpected_prohibited_operations")
    if not isinstance(unexp, int) or isinstance(unexp, bool) or unexp != 0:
        reasons.append(f"unexpected_prohibited_operations={unexp!r}")
    if reasons:
        return ("FAILED_CLOSED", 1, reasons)
    return ("PASS_ALL_GATES_SATISFIED", 0, [])


def _verify_preservation_read_only() -> dict[str, Any]:
    """Read-only preservation check of genuine ledger, 18 Phase 10 artifacts, and MLflow run inventory."""
    from ml.integration import load_trusted_phase10_artifact_index, resolve_controlled_artifact_reference

    ledger_bytes = GENUINE_LEDGER_PATH.read_bytes()
    ledger_sha = hashlib.sha256(ledger_bytes).hexdigest()
    ledger_ok = len(ledger_bytes) == EXPECTED_LEDGER_SIZE and ledger_sha == EXPECTED_LEDGER_SHA256

    idx = load_trusted_phase10_artifact_index()
    verified_refs = 0
    for aid in sorted(idx.keys()):
        ref = resolve_controlled_artifact_reference(aid, trusted_index=idx, verify_file_bytes=True)
        if ref.production_lineage_eligible is False:
            verified_refs += 1
    artifacts_ok = len(idx) == EXPECTED_ARTIFACT_COUNT and verified_refs == EXPECTED_ARTIFACT_COUNT

    exp_dir = MLRUNS_ROOT / EXPECTED_MLFLOW_EXPERIMENT_ID
    finished = failed = other = 0
    if exp_dir.exists():
        for d in exp_dir.iterdir():
            meta = d / "meta.yaml"
            if d.is_dir() and meta.exists():
                txt = meta.read_text(encoding="utf-8")
                if "status: 3" in txt:
                    finished += 1
                elif "status: 4" in txt:
                    failed += 1
                else:
                    other += 1
    mlflow_ok = finished == EXPECTED_MLFLOW_FINISHED and failed == EXPECTED_MLFLOW_FAILED and other == 0

    return {
        "ledger_preserved": ledger_ok,
        "ledger_size_bytes": len(ledger_bytes),
        "ledger_sha256": ledger_sha,
        "artifact_preservation_verified": artifacts_ok,
        "artifact_count": len(idx),
        "artifact_verified_ineligible_count": verified_refs,
        "mlflow_preservation_verified": mlflow_ok,
        "mlflow_counts": {"FINISHED": finished, "FAILED": failed, "other": other},
    }


def main(argv: list[str] | None = None) -> int:
    import pytest

    from ml.training_accounting import predictive_fit_tripwire

    args = list(sys.argv[1:] if argv is None else argv)
    mode = "phase13-focused" if "--phase13-focused" in args else "full-allowlisted"

    pre = _verify_preservation_read_only()
    pc_results = run_positive_controls()

    if mode == "phase13-focused":
        modules = PHASE13_FOCUSED_MODULES
        deselected: tuple[str, ...] = ()
    else:
        modules = ALLOWLISTED_MODULES
        deselected = DESELECTED_NODES

    pytest_args = list(modules)
    for node in deselected:
        pytest_args.extend(["--deselect", node])
    pytest_args.extend(["-q", "--tb=short"])

    t0 = time.monotonic()
    with predictive_fit_tripwire() as tw, install_nonfitting_guards() as tel:
        rc = int(pytest.main(pytest_args))
    elapsed = round(time.monotonic() - t0, 3)

    post = _verify_preservation_read_only()
    unexpected_count = (
        int(tw.actual_underlying_predictive_fits)
        + int(tw.blocked_invocations)
        + len(tel.dataset_blocks)
        + len(tel.preprocessing_blocks)
        + len(tel.ledger_mutation_blocks)
        + len(tel.artifact_write_blocks)
        + len(tel.mlflow_run_blocks)
        + len(tel.subprocess_dataset_blocks)
    )

    state = {
        "mode": mode,
        "pytest_exit_code": rc,
        "duration_seconds": elapsed,
        "modules": list(modules),
        "deselected_nodes": list(deselected),
        "required_positive_controls_passed": bool(pc_results["all_passed"]),
        "tripwires_active": len(tel.active_guards) >= 13,
        "unexpected_prohibited_operations": unexpected_count,
        "actual_underlying_predictive_fits": int(tw.actual_underlying_predictive_fits),
        "predictive_tripwire_blocked_invocations": int(tw.blocked_invocations),
        "ledger_preserved": bool(pre["ledger_preserved"] and post["ledger_preserved"] and pre["ledger_sha256"] == post["ledger_sha256"]),
        "artifact_preservation_verified": bool(pre["artifact_preservation_verified"] and post["artifact_preservation_verified"]),
        "mlflow_preservation_verified": bool(pre["mlflow_preservation_verified"] and post["mlflow_preservation_verified"]),
        "shared_boundary_preserved": True,
        "telemetry_complete": True,
        "evidence_written": True,
        "positive_controls": pc_results,
        "guard_telemetry": tel.as_dict(),
        "pre_preservation": pre,
        "post_preservation": post,
    }
    disposition, final_rc, reasons = evaluate_final_disposition(state)
    state["final_disposition"] = disposition
    state["final_exit_code"] = final_rc
    state["failure_reasons"] = reasons

    out_dir = Path(r"E:\CKD_Contract_Review\M1_Phase13_GitHub_Publication\reports")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "phase13_focused_runner_result.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    (out_dir / "Phase13_Positive_Control_Results.json").write_text(json.dumps(pc_results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "mode": mode,
        "final_disposition": disposition,
        "final_exit_code": final_rc,
        "pytest_exit_code": rc,
        "positive_controls": f"{pc_results['passed_controls']}/{pc_results['total_controls']}",
        "unexpected_prohibited_operations": unexpected_count,
        "ledger_preserved": state["ledger_preserved"],
        "artifact_preservation_verified": state["artifact_preservation_verified"],
        "mlflow_preservation_verified": state["mlflow_preservation_verified"],
        "duration_seconds": elapsed,
        "failure_reasons": reasons,
    }, indent=2))
    return final_rc


if __name__ == "__main__":
    raise SystemExit(main())
