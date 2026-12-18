"""Phase 3.1 regression and boundary-hardening tests for M1-P3-002 through M1-P3-006."""

from __future__ import annotations

import copy
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from ml.config import (
    MAX_YAML_DEPTH,
    MAX_YAML_NODES,
    ConfigErrorCode,
    ConfigurationError,
    load_development_config,
    resolve_artifact_root_path,
)
from ml.config.loader import _inspect_yaml_events_and_structure

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "configs" / "ml" / "development.yaml"


def _base_dict() -> dict:
    return yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))


def _write_yaml(path: Path, data: dict) -> Path:
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# M1-P3-002 — Artifact layout template traversal & exact template hardening
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_template",
    [
        "../{campaign_id}/{experiment_id}/attempt_{attempt:03d}",
        "/{campaign_id}/{experiment_id}/attempt_{attempt:03d}",
        "{campaign_id}/{experiment_id}/extra/attempt_{attempt:03d}",
        "{campaign_id}/{experiment_id}/attempt_{attempt:03d}/{unknown}",
        "{campaign_id}/{campaign_id}/{experiment_id}/attempt_{attempt:03d}",
        "{campaign_id}/{experiment_id}/attempt_{attempt:04d}",
        "{campaign_id!r}/{experiment_id}/attempt_{attempt:03d}",
        "{campaign_id}\\{experiment_id}/attempt_{attempt:03d}",
        "{campaign_id}/{experiment_id}/attempt_{attempt:03d}/trailing",
        "{campaign_id}/{experiment_id}/attempt_{attempt:03d}\n",
        "{campaign_id}/{experiment_id}/attempt_{attempt:03d} ",
    ],
)
def test_m1_p3_002_artifact_layout_template_rejects_traversal_and_mutations(
    tmp_path: Path, bad_template: str
) -> None:
    d = _base_dict()
    d["artifacts"]["layout_template"] = bad_template
    p = _write_yaml(tmp_path / "bad_layout.yaml", d)
    with pytest.raises(ConfigurationError) as exc:
        load_development_config(p, project_root=tmp_path)
    assert exc.value.code in {
        ConfigErrorCode.CONFIG_PATH_ESCAPE,
        ConfigErrorCode.CONFIG_PATH_INVALID,
        ConfigErrorCode.CONFIG_SCHEMA_INVALID,
    }


# ---------------------------------------------------------------------------
# M1-P3-003 — Artifact root protected namespace & boundary hardening
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("good_root", ["artifacts", "artifacts/dev_runs"])
def test_m1_p3_003_artifact_root_accepts_authorized_namespace(
    tmp_path: Path, good_root: str
) -> None:
    d = _base_dict()
    d["artifacts"]["local_root"] = good_root
    p = _write_yaml(tmp_path / "ok_art.yaml", d)
    cfg = load_development_config(p, project_root=tmp_path)
    assert cfg.artifacts.local_root == good_root
    assert not (tmp_path / "artifacts").exists()


@pytest.mark.parametrize(
    "bad_root",
    [
        "data/datasets",
        "data",
        "data/schema",
        "data/reports",
        "restricted",
        "final_test",
        "ml",
        "ml/config",
        "tests",
        "docs",
        "scripts",
        "reports",
        "configs",
        "shared",
        ".git",
        ".venv",
        "mlruns",
        "other_artifacts",
        "Artifacts",
        "artifacts/../data/datasets",
    ],
)
def test_m1_p3_003_artifact_root_rejects_protected_and_unbound_roots(
    tmp_path: Path, bad_root: str
) -> None:
    d = _base_dict()
    d["artifacts"]["local_root"] = bad_root
    p = _write_yaml(tmp_path / "bad_art.yaml", d)
    with pytest.raises(ConfigurationError) as exc:
        load_development_config(p, project_root=tmp_path)
    assert exc.value.code in {
        ConfigErrorCode.CONFIG_PATH_ESCAPE,
        ConfigErrorCode.CONFIG_PATH_INVALID,
    }


def test_m1_p3_003_artifact_root_rejects_junction_pointing_to_data(tmp_path: Path) -> None:
    if os.name != "nt":
        pytest.skip("Windows NTFS junction test is Windows-only.")
    data_dir = tmp_path / "data" / "datasets"
    data_dir.mkdir(parents=True)
    artifacts_junction = tmp_path / "artifacts"
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(artifacts_junction), str(data_dir)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        pytest.skip(f"NTFS junction creation unsupported: {proc.stderr}")

    with pytest.raises(ConfigurationError) as exc:
        resolve_artifact_root_path("artifacts", project_root=tmp_path)
    assert exc.value.code == ConfigErrorCode.CONFIG_PATH_ESCAPE


def test_m1_p3_003_adjacent_tracking_uri_rejects_protected_namespace(tmp_path: Path) -> None:
    d = _base_dict()
    d["tracking"]["tracking_uri"] = "file:./data/datasets"
    p = _write_yaml(tmp_path / "bad_trk_data.yaml", d)
    with pytest.raises(ConfigurationError) as exc:
        load_development_config(p, project_root=tmp_path)
    assert exc.value.code == ConfigErrorCode.CONFIG_TRACKING_INVALID


# ---------------------------------------------------------------------------
# M1-P3-004 — Complete active model search domains hardening
# ---------------------------------------------------------------------------


def test_m1_p3_004_incomplete_or_mutated_active_domains_rejected(tmp_path: Path) -> None:
    # Original reproduction: empty logistic_regression active_domain
    d = _base_dict()
    d["model_search_domains"]["models"]["logistic_regression"]["active_domain"] = {}
    with pytest.raises(ConfigurationError) as exc1:
        load_development_config(_write_yaml(tmp_path / "lr_empty.yaml", d), project_root=tmp_path)
    assert exc1.value.code == ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID

    # Missing parameter in random_forest and xgboost
    d2 = _base_dict()
    del d2["model_search_domains"]["models"]["random_forest"]["active_domain"]["max_features"]
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "rf_miss.yaml", d2), project_root=tmp_path)

    d3 = _base_dict()
    del d3["model_search_domains"]["models"]["xgboost"]["active_domain"]["reg_lambda"]
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "xgb_miss.yaml", d3), project_root=tmp_path)

    # Unexpected parameter in active_domain
    d4 = _base_dict()
    d4["model_search_domains"]["models"]["logistic_regression"]["active_domain"]["tol"] = {
        "type": "float_range",
        "min": 1e-5,
        "max": 1e-3,
        "log": True,
    }
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "lr_extra.yaml", d4), project_root=tmp_path)

    # Wrong domain type / out-of-policy bounds / wrong step / wrong log policy
    mutations = [
        ("logistic_regression", "C", {"type": "float_range", "min": 0.01, "max": 100.0, "log": True}),
        ("logistic_regression", "C", {"type": "float_range", "min": 0.01, "max": 10.0, "log": False}),
        ("logistic_regression", "penalty", {"type": "categorical", "choices": ["l1", "elasticnet"]}),
        ("random_forest", "n_estimators", {"type": "int_range", "min": 100, "max": 250, "step": 25}),
        ("random_forest", "max_depth", {"type": "int_range", "min": 4, "max": 16, "step": 4}),
        ("xgboost", "max_depth", {"type": "int_range", "min": 2, "max": 8, "step": 1}),
        ("xgboost", "subsample", {"type": "float_range", "min": 0.7, "max": 1.0, "log": True}),
        ("xgboost", "scale_pos_weight", {"type": "categorical", "choices": [True, 2, 3]}),
    ]
    for idx, (model_name, param, spec) in enumerate(mutations):
        dm = _base_dict()
        dm["model_search_domains"]["models"][model_name]["active_domain"][param] = spec
        with pytest.raises(ConfigurationError) as exc_m:
            load_development_config(_write_yaml(tmp_path / f"dom_mut_{idx}.yaml", dm), project_root=tmp_path)
        assert exc_m.value.code == ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID


# ---------------------------------------------------------------------------
# M1-P3-005 — Exact fixed & runtime-resolved parameter inventories
# ---------------------------------------------------------------------------


def test_m1_p3_005_unknown_missing_and_bool_bypass_fixed_params_rejected(tmp_path: Path) -> None:
    # Original reproduction: unknown_parameter in random_forest.fixed_parameters
    d = _base_dict()
    d["model_search_domains"]["models"]["random_forest"]["fixed_parameters"]["unknown_parameter"] = 123
    with pytest.raises(ConfigurationError) as exc1:
        load_development_config(_write_yaml(tmp_path / "rf_unk.yaml", d), project_root=tmp_path)
    assert exc1.value.code == ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID

    # Missing fixed parameter
    d2 = _base_dict()
    del d2["model_search_domains"]["models"]["xgboost"]["fixed_parameters"]["gamma"]
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "xgb_miss_fix.yaml", d2), project_root=tmp_path)

    # Boolean / float equality bypasses (False == 0, True == 1, 42.0 == 42)
    bypasses = [
        ("xgboost", "gamma", False),
        ("xgboost", "reg_alpha", False),
        ("random_forest", "random_state", 42.0),
        ("logistic_regression", "max_iter", 2000.0),
        ("dummy_prior", "extra_kwarg", "x"),
    ]
    for idx, (model_name, key, val) in enumerate(bypasses):
        db = _base_dict()
        db["model_search_domains"]["models"][model_name]["fixed_parameters"][key] = val
        with pytest.raises(ConfigurationError) as exc_b:
            load_development_config(_write_yaml(tmp_path / f"fix_byp_{idx}.yaml", db), project_root=tmp_path)
        assert exc_b.value.code == ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID

    # Runtime-resolved parameter inventory tampering
    rt_mutations = [
        ("random_forest", []),
        ("xgboost", ["n_jobs", "device"]),
        ("logistic_regression", ["n_jobs"]),
    ]
    for idx, (model_name, rt_list) in enumerate(rt_mutations):
        dr = _base_dict()
        dr["model_search_domains"]["models"][model_name]["runtime_resolved_parameters"] = rt_list
        with pytest.raises(ConfigurationError) as exc_r:
            load_development_config(_write_yaml(tmp_path / f"rt_{idx}.yaml", dr), project_root=tmp_path)
        assert exc_r.value.code == ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID


# ---------------------------------------------------------------------------
# M1-P3-006 — Controlled deeply nested YAML rejection before composition
# ---------------------------------------------------------------------------


def test_m1_p3_006_deeply_nested_yaml_rejected_with_configuration_error(tmp_path: Path) -> None:
    initial_rec_limit = sys.getrecursionlimit()

    # Original reproduction: deeply nested flow sequence (1500 levels)
    seq_file = tmp_path / "deep_seq_1500.yaml"
    seq_file.write_text("x: " + "[" * 1500 + "0" + "]" * 1500, encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_seq:
        load_development_config(seq_file, project_root=tmp_path)
    assert exc_seq.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR

    # Deeply nested mapping (1500 levels)
    map_file = tmp_path / "deep_map_1500.yaml"
    map_file.write_text("{" * 1500 + "a: 0" + "}" * 1500, encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_map:
        load_development_config(map_file, project_root=tmp_path)
    assert exc_map.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR

    # Exact depth boundary: MAX_YAML_DEPTH (16) passes structural inspection; 17 fails
    seq_depth_16 = "[" * (MAX_YAML_DEPTH - 1) + "0" + "]" * (MAX_YAML_DEPTH - 1)
    _inspect_yaml_events_and_structure(seq_depth_16)  # scalar 0 is at depth 16

    seq_depth_17 = "[" * MAX_YAML_DEPTH + "0" + "]" * MAX_YAML_DEPTH
    with pytest.raises(ConfigurationError) as exc_d17:
        _inspect_yaml_events_and_structure(seq_depth_17)
    assert exc_d17.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR

    # Mapping depth boundary: 16 passes, 17 fails
    map_depth_16 = "{" * (MAX_YAML_DEPTH - 1) + "a: 0" + "}" * (MAX_YAML_DEPTH - 1)
    _inspect_yaml_events_and_structure(map_depth_16)

    map_depth_17 = "{" * MAX_YAML_DEPTH + "a: 0" + "}" * MAX_YAML_DEPTH
    with pytest.raises(ConfigurationError) as exc_m17:
        _inspect_yaml_events_and_structure(map_depth_17)
    assert exc_m17.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR

    # Node count boundary: 1 root seq + 1999 scalar items = 2000 passes; +2000 = 2001 fails
    items_2000 = "[" + ", ".join(["0"] * (MAX_YAML_NODES - 1)) + "]"
    _inspect_yaml_events_and_structure(items_2000)

    items_2001 = "[" + ", ".join(["0"] * MAX_YAML_NODES) + "]"
    with pytest.raises(ConfigurationError) as exc_n2001:
        _inspect_yaml_events_and_structure(items_2001)
    assert exc_n2001.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR

    assert sys.getrecursionlimit() == initial_rec_limit
