"""Phase 10 (M1-A22) genuine local MLflow experiment tracking & retrieval verifier.

DEC-15 remains OPEN — hierarchy implemented here is a provisional local Phase 10 convention only.
Strictly local file store (`mlruns/`), zero remote tracking, zero model registry, zero champion aliases,
zero patient-level rows/IDs/predictions, zero duplicate joblib serialization.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import mlflow
from mlflow.tracking import MlflowClient

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MLRUNS_DIR = REPO_ROOT / "mlruns"
DEFAULT_EXPERIMENT_NAME = "ckd-agent-loop-v2-dev"


def get_local_tracking_uri(mlruns_dir: Path = DEFAULT_MLRUNS_DIR) -> str:
    target = Path(mlruns_dir).resolve(strict=False)
    target.mkdir(parents=True, exist_ok=True)
    return target.as_uri()


def ensure_local_experiment(
    *,
    mlruns_dir: Path = DEFAULT_MLRUNS_DIR,
    experiment_name: str = DEFAULT_EXPERIMENT_NAME,
) -> tuple[str, str]:
    """Ensure local file-backed MLflow experiment exists; returns (tracking_uri, experiment_id)."""
    uri = get_local_tracking_uri(mlruns_dir)
    client = MlflowClient(tracking_uri=uri)
    exp = client.get_experiment_by_name(experiment_name)
    if exp is None:
        exp_id = client.create_experiment(experiment_name)
    else:
        exp_id = exp.experiment_id
    return uri, str(exp_id)


def _safe_log_json_artifact(client: MlflowClient, run_id: str, filename: str, payload: dict[str, Any]) -> None:
    with tempfile.TemporaryDirectory(prefix="mlflow_json_") as td:
        p = Path(td) / filename
        p.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        client.log_artifact(run_id, str(p), artifact_path="metadata")


def _safe_float_metrics(mapping: dict[str, Any], prefix: str) -> tuple[dict[str, float], dict[str, str]]:
    """Log strictly finite numeric metrics; record None/undefined reasons separately (never replace with 0)."""
    logged: dict[str, float] = {}
    undefined: dict[str, str] = {}
    for k, v in mapping.items():
        if v is None:
            undefined[f"{prefix}{k}"] = "undefined_none"
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            fv = float(v)
            if fv == fv and abs(fv) != float("inf"):
                logged[f"{prefix}{k}"] = fv
            else:
                undefined[f"{prefix}{k}"] = "non_finite"
    return logged, undefined


def start_local_run(
    *,
    tracking_uri: str,
    experiment_id: str,
    run_name: str,
    tags: dict[str, str],
    params: dict[str, Any],
) -> tuple[MlflowClient, str]:
    client = MlflowClient(tracking_uri=tracking_uri)
    run = client.create_run(experiment_id=experiment_id, run_name=run_name, tags=tags)
    rid = run.info.run_id
    for k, v in params.items():
        sval = str(v)
        if len(sval) > 500:
            sval = sval[:500]
        client.log_param(rid, k, sval)
    return client, rid


def finish_local_run(
    client: MlflowClient,
    run_id: str,
    *,
    status: str = "FINISHED",
    metrics: dict[str, Any] | None = None,
    metric_prefix: str = "",
    undefined_reasons: dict[str, str] | None = None,
    json_artifacts: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    logged_names: list[str] = []
    undef_map: dict[str, str] = dict(undefined_reasons or {})
    if metrics:
        clean_m, auto_undef = _safe_float_metrics(metrics, metric_prefix)
        undef_map.update(auto_undef)
        for mk, mv in clean_m.items():
            client.log_metric(run_id, mk, mv)
            logged_names.append(mk)
    if undef_map:
        client.set_tag(run_id, "ckd.undefined_metrics_present", "true")
        _safe_log_json_artifact(client, run_id, "undefined_metric_reasons.json", undef_map)
    if json_artifacts:
        for fn, obj in json_artifacts.items():
            _safe_log_json_artifact(client, run_id, fn, obj)
    client.set_terminated(run_id, status=status)
    return {"run_id": run_id, "status": status, "logged_metrics_count": len(logged_names)}


def verify_mlflow_runs_retrieval(
    *,
    tracking_uri: str,
    experiment_id: str,
    expected_runs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Retrieve and verify every expected MLflow run via MlflowClient (real tracking store check)."""
    client = MlflowClient(tracking_uri=tracking_uri)
    verified: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for exp in expected_runs:
        rid = exp["run_id"]
        try:
            r = client.get_run(rid)
            checks = {
                "experiment_id_match": r.info.experiment_id == experiment_id,
                "status_match": r.info.status == exp.get("expected_status", "FINISHED"),
                "parent_tag_match": (
                    exp.get("expected_parent_run_id") is None
                    or r.data.tags.get("mlflow.parentRunId") == exp["expected_parent_run_id"]
                ),
                "reservation_tag_match": (
                    exp.get("expected_reservation_id") is None
                    or r.data.tags.get("ckd.reservation_id") == exp["expected_reservation_id"]
                ),
                "artifact_sha_tag_match": (
                    exp.get("expected_artifact_sha256") is None
                    or r.data.tags.get("ckd.artifact_sha256") == exp["expected_artifact_sha256"]
                ),
                "production_ineligible_tag": r.data.tags.get("ckd.production_lineage_eligible") == "false",
            }
            all_ok = all(checks.values())
            entry = {
                "run_id": rid,
                "run_name": r.info.run_name,
                "status": r.info.status,
                "checks": checks,
                "param_count": len(r.data.params),
                "metric_count": len(r.data.metrics),
                "tag_count": len(r.data.tags),
                "verified": all_ok,
            }
            verified.append(entry)
            if not all_ok:
                failures.append(entry)
        except Exception as exc:
            failures.append({"run_id": rid, "verified": False, "error": type(exc).__name__})
    return {
        "tracking_uri": tracking_uri,
        "experiment_id": experiment_id,
        "mlflow_version": mlflow.__version__,
        "expected_run_count": len(expected_runs),
        "verified_run_count": sum(1 for v in verified if v["verified"]),
        "failure_count": len(failures),
        "all_verified": len(failures) == 0 and len(verified) == len(expected_runs),
        "runs": verified,
        "failures": failures,
    }
