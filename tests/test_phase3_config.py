"""Phase 3 tests for strict configuration loading, schemas, domains, and isolation."""

from __future__ import annotations

import ast
import copy
import sys
from pathlib import Path
from types import MappingProxyType

import pytest
import yaml

from ml.config import (
    MAX_CONFIG_FILE_BYTES,
    ConfigErrorCode,
    ConfigurationError,
    DevelopmentConfig,
    load_development_config,
    resolve_future_mlflow_tracking_uri,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "configs" / "ml" / "development.yaml"


def _load_raw_default_dict() -> dict:
    return yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))


def _write_yaml(path: Path, data: dict) -> Path:
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# A. Configuration loading
# ---------------------------------------------------------------------------


def test_valid_development_config_loads(tmp_path: Path) -> None:
    cfg_path = _write_yaml(tmp_path / "development.yaml", _load_raw_default_dict())
    cfg = load_development_config(cfg_path, project_root=tmp_path)
    assert isinstance(cfg, DevelopmentConfig)
    assert cfg.execution_policy.operation_scope == "DEVELOPMENT_TRAINING"
    assert cfg.execution_policy.training_execution_enabled is False
    assert cfg.tracking.active is False


def test_missing_config_file_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(tmp_path / "missing.yaml", project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_FILE_NOT_FOUND


def test_invalid_utf8_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "bad_utf8.yaml"
    bad.write_bytes(b"\xff\xfe\x00\x80invalid_utf8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(bad, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR


def test_malformed_yaml_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "malformed.yaml"
    bad.write_text("config_identity:\n  config_id: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(bad, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR


def test_duplicate_mapping_keys_rejected(tmp_path: Path) -> None:
    raw = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")
    # Inject duplicate key inside execution_policy
    modified = raw.replace(
        '  operation_scope: "DEVELOPMENT_TRAINING"',
        '  operation_scope: "DEVELOPMENT_TRAINING"\n  operation_scope: "PRODUCTION"',
    )
    bad = tmp_path / "dup_key.yaml"
    bad.write_text(modified, encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(bad, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_DUPLICATE_KEY


def test_unsupported_custom_yaml_tag_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "tag.yaml"
    bad.write_text("config_identity:\n  config_id: !!python/object/apply:os.system ['echo hi']\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(bad, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR


def test_excessive_file_size_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "huge.yaml"
    bad.write_text("a: '" + ("x" * (MAX_CONFIG_FILE_BYTES + 100)) + "'\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(bad, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR


def test_excessive_nesting_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "deep.yaml"
    nested = "leaf: 1\n"
    for i in range(25):
        nested = f"n{i}:\n" + "\n".join("  " + line for line in nested.splitlines()) + "\n"
    bad.write_text(nested, encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(bad, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR


def test_cyclic_yaml_structure_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "cyclic.yaml"
    bad.write_text("a: &self_ref\n  loop: *self_ref\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(bad, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR


def test_unsafe_alias_expansion_rejected(tmp_path: Path) -> None:
    bad = tmp_path / "billion_laughs.yaml"
    bad.write_text(
        "a: &a ['lol', 'lol']\nb: &b [*a, *a]\nc: &c [*b, *b]\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(bad, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_PARSE_ERROR


@pytest.mark.parametrize("payload", ["- item1\n- item2\n", "just_a_string\n", "42\n"])
def test_invalid_top_level_structure_rejected(tmp_path: Path, payload: str) -> None:
    bad = tmp_path / "top_level.yaml"
    bad.write_text(payload, encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(bad, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_SCHEMA_INVALID


def test_unknown_top_level_and_nested_fields_rejected(tmp_path: Path) -> None:
    data = _load_raw_default_dict()
    data["unexpected_top"] = 1
    p1 = _write_yaml(tmp_path / "unknown_top.yaml", data)
    with pytest.raises(ConfigurationError) as exc_info:
        load_development_config(p1, project_root=tmp_path)
    assert exc_info.value.code == ConfigErrorCode.CONFIG_SCHEMA_INVALID

    data2 = _load_raw_default_dict()
    data2["resources"]["unexpected_nested"] = "bad"
    p2 = _write_yaml(tmp_path / "unknown_nested.yaml", data2)
    with pytest.raises(ConfigurationError) as exc_info2:
        load_development_config(p2, project_root=tmp_path)
    assert exc_info2.value.code == ConfigErrorCode.CONFIG_RESOURCE_INVALID


# ---------------------------------------------------------------------------
# B. Strict scalar and structural validation + immutability
# ---------------------------------------------------------------------------


def test_bool_as_int_and_numeric_string_rejected(tmp_path: Path) -> None:
    data = _load_raw_default_dict()
    data["resources"]["default_estimator_n_jobs"] = True
    p1 = _write_yaml(tmp_path / "bool_int.yaml", data)
    with pytest.raises(ConfigurationError) as exc1:
        load_development_config(p1, project_root=tmp_path)
    assert exc1.value.code == ConfigErrorCode.CONFIG_RESOURCE_INVALID

    data2 = _load_raw_default_dict()
    data2["scientific_metrics"]["decision_threshold"] = "0.5"
    p2 = _write_yaml(tmp_path / "num_str.yaml", data2)
    with pytest.raises(ConfigurationError) as exc2:
        load_development_config(p2, project_root=tmp_path)
    assert exc2.value.code == ConfigErrorCode.CONFIG_SCHEMA_INVALID


def test_nan_and_infinity_rejected(tmp_path: Path) -> None:
    raw = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")
    for token in (".nan", ".inf", "-.inf"):
        bad = tmp_path / f"bad_{token.strip('.')}.yaml"
        bad.write_text(raw.replace("decision_threshold: 0.5", f"decision_threshold: {token}"), encoding="utf-8")
        with pytest.raises(ConfigurationError):
            load_development_config(bad, project_root=tmp_path)


def test_invalid_versions_rejected(tmp_path: Path) -> None:
    data = _load_raw_default_dict()
    data["config_identity"]["config_version"] = "9.9.9-bad"
    p1 = _write_yaml(tmp_path / "bad_cfg_ver.yaml", data)
    with pytest.raises(ConfigurationError) as exc1:
        load_development_config(p1, project_root=tmp_path)
    assert exc1.value.code == ConfigErrorCode.CONFIG_UNSUPPORTED_VERSION

    data2 = _load_raw_default_dict()
    data2["cross_validation"]["evaluation_protocol_version"] = "v99-invalid"
    p2 = _write_yaml(tmp_path / "bad_cv_ver.yaml", data2)
    with pytest.raises(ConfigurationError) as exc2:
        load_development_config(p2, project_root=tmp_path)
    assert exc2.value.code == ConfigErrorCode.CONFIG_UNSUPPORTED_VERSION


def test_duplicate_feature_and_model_identifiers_rejected(tmp_path: Path) -> None:
    data = _load_raw_default_dict()
    data["feature_target_policy"]["eligible_predictors"][-1] = "age_years"
    p1 = _write_yaml(tmp_path / "dup_feat.yaml", data)
    with pytest.raises(ConfigurationError) as exc1:
        load_development_config(p1, project_root=tmp_path)
    assert exc1.value.code == ConfigErrorCode.CONFIG_FEATURE_INVALID

    raw = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")
    dup_model = raw.replace(
        "    xgboost:\n      model_family: \"xgboost\"",
        "    dummy_prior:\n      model_family: \"dummy_prior\"\n    xgboost:\n      model_family: \"xgboost\"",
    )
    p2 = tmp_path / "dup_model.yaml"
    p2.write_text(dup_model, encoding="utf-8")
    with pytest.raises(ConfigurationError) as exc2:
        load_development_config(p2, project_root=tmp_path)
    assert exc2.value.code == ConfigErrorCode.CONFIG_DUPLICATE_KEY


def test_deep_immutability_blocks_nested_mutation(tmp_path: Path) -> None:
    cfg_path = _write_yaml(tmp_path / "dev.yaml", _load_raw_default_dict())
    cfg = load_development_config(cfg_path, project_root=tmp_path)
    assert isinstance(cfg.model_search_domains.models, MappingProxyType)
    assert isinstance(cfg.feature_target_policy.eligible_predictors, tuple)
    with pytest.raises(Exception):
        cfg.execution_policy.operation_scope = "PRODUCTION"  # type: ignore[misc]
    with pytest.raises(TypeError):
        cfg.model_search_domains.models["xgboost"].fixed_parameters["device"] = "cuda"  # type: ignore[index]


# ---------------------------------------------------------------------------
# C. Development scope
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_scope",
    ["OFFICIAL_VALIDATION", "RESTRICTED_FINAL_EVALUATION", "PRODUCTION", "UNKNOWN_SCOPE"],
)
def test_unsupported_operation_scopes_rejected(tmp_path: Path, bad_scope: str) -> None:
    data = _load_raw_default_dict()
    data["execution_policy"]["operation_scope"] = bad_scope
    p = _write_yaml(tmp_path / "scope.yaml", data)
    with pytest.raises(ConfigurationError) as exc:
        load_development_config(p, project_root=tmp_path)
    assert exc.value.code == ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE


def test_forged_authorization_boolean_rejected(tmp_path: Path) -> None:
    data = _load_raw_default_dict()
    data["execution_policy"]["authorized"] = True
    p = _write_yaml(tmp_path / "forged_auth.yaml", data)
    with pytest.raises(ConfigurationError) as exc:
        load_development_config(p, project_root=tmp_path)
    assert exc.value.code == ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE

    data2 = _load_raw_default_dict()
    data2["execution_policy"]["training_execution_enabled"] = True
    p2 = _write_yaml(tmp_path / "train_enabled.yaml", data2)
    with pytest.raises(ConfigurationError) as exc2:
        load_development_config(p2, project_root=tmp_path)
    assert exc2.value.code == ConfigErrorCode.CONFIG_UNSUPPORTED_SCOPE


# ---------------------------------------------------------------------------
# E. Feature and target policy
# ---------------------------------------------------------------------------


def test_mean_hba1c_pct_and_unknown_and_leakage_predictors_rejected(tmp_path: Path) -> None:
    # mean_hba1c_pct rejected
    data = _load_raw_default_dict()
    idx = data["feature_target_policy"]["eligible_predictors"].index("mean_hba1c")
    data["feature_target_policy"]["eligible_predictors"][idx] = "mean_hba1c_pct"
    p1 = _write_yaml(tmp_path / "bad_hba1c.yaml", data)
    with pytest.raises(ConfigurationError) as exc1:
        load_development_config(p1, project_root=tmp_path)
    assert exc1.value.code == ConfigErrorCode.CONFIG_FEATURE_INVALID

    # unknown predictor rejected
    data2 = _load_raw_default_dict()
    data2["feature_target_policy"]["eligible_predictors"][0] = "unknown_feature_x"
    p2 = _write_yaml(tmp_path / "unknown_feat.yaml", data2)
    with pytest.raises(ConfigurationError) as exc2:
        load_development_config(p2, project_root=tmp_path)
    assert exc2.value.code == ConfigErrorCode.CONFIG_FEATURE_INVALID

    # metadata, primary target, optional target, future-derived leakage rejected
    for leak_col in (
        "patient_id",
        "landmark_id",
        "simulated_decline_5pct_12m",
        "simulated_decline_10pct_12m",
        "future_egfr_change_12m",
    ):
        d = _load_raw_default_dict()
        d["feature_target_policy"]["eligible_predictors"][0] = leak_col
        p = _write_yaml(tmp_path / f"leak_{leak_col}.yaml", d)
        with pytest.raises(ConfigurationError) as exc:
            load_development_config(p, project_root=tmp_path)
        assert exc.value.code == ConfigErrorCode.CONFIG_TARGET_LEAKAGE


# ---------------------------------------------------------------------------
# F. CV and preprocessing policy
# ---------------------------------------------------------------------------


def test_cv_and_preprocessing_violations_rejected(tmp_path: Path) -> None:
    mutations = [
        ("cross_validation", "n_splits", 10),
        ("cross_validation", "grouping_key", "landmark_id"),
        ("cross_validation", "splitter", "KFold"),
        ("cross_validation", "dataset_scope", "OFFICIAL_VALIDATION"),
        ("cross_validation", "random_seed", -1),
        ("preprocessing", "fit_scope", "GLOBAL"),
        ("preprocessing", "pre_split_oversampling_allowed", True),
        ("preprocessing", "constant_feature_policy", "GLOBAL_DROP"),
    ]
    for i, (section, key, val) in enumerate(mutations):
        d = _load_raw_default_dict()
        d[section][key] = val
        p = _write_yaml(tmp_path / f"cv_pre_{i}.yaml", d)
        with pytest.raises(ConfigurationError):
            load_development_config(p, project_root=tmp_path)


# ---------------------------------------------------------------------------
# G. Model domains
# ---------------------------------------------------------------------------


def test_model_domain_violations_rejected(tmp_path: Path) -> None:
    # Unknown model
    d = _load_raw_default_dict()
    d["model_search_domains"]["models"]["catboost"] = copy.deepcopy(
        d["model_search_domains"]["models"]["xgboost"]
    )
    d["model_search_domains"]["models"]["catboost"]["model_family"] = "catboost"
    with pytest.raises(ConfigurationError) as exc:
        load_development_config(_write_yaml(tmp_path / "m_unk.yaml", d), project_root=tmp_path)
    assert exc.value.code == ConfigErrorCode.CONFIG_MODEL_DOMAIN_INVALID

    # Invalid bounds (min > max)
    d = _load_raw_default_dict()
    d["model_search_domains"]["models"]["random_forest"]["active_domain"]["n_estimators"]["min"] = 300
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "m_bounds.yaml", d), project_root=tmp_path)

    # Invalid step (<= 0)
    d = _load_raw_default_dict()
    d["model_search_domains"]["models"]["random_forest"]["active_domain"]["n_estimators"]["step"] = 0
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "m_step.yaml", d), project_root=tmp_path)

    # Nonpositive log bound
    d = _load_raw_default_dict()
    d["model_search_domains"]["models"]["logistic_regression"]["active_domain"]["C"]["min"] = 0.0
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "m_log.yaml", d), project_root=tmp_path)

    # Duplicate categorical choice
    d = _load_raw_default_dict()
    d["model_search_domains"]["models"]["xgboost"]["active_domain"]["scale_pos_weight"]["choices"] = [1, 1, 2]
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "m_dup_cat.yaml", d), project_root=tmp_path)

    # Fixed/search conflict
    d = _load_raw_default_dict()
    d["model_search_domains"]["models"]["random_forest"]["active_domain"]["bootstrap"] = {
        "type": "categorical",
        "choices": [True, False],
    }
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "m_conflict.yaml", d), project_root=tmp_path)

    # Runtime resource parameter used in search domain
    d = _load_raw_default_dict()
    d["model_search_domains"]["models"]["random_forest"]["active_domain"]["n_jobs"] = {
        "type": "int_range",
        "min": 1,
        "max": 4,
        "step": 1,
    }
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "m_njobs.yaml", d), project_root=tmp_path)

    # Unsupported GPU configuration
    d = _load_raw_default_dict()
    d["model_search_domains"]["models"]["xgboost"]["fixed_parameters"]["device"] = "cuda"
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "m_gpu.yaml", d), project_root=tmp_path)


# ---------------------------------------------------------------------------
# H. Metric policy
# ---------------------------------------------------------------------------


def test_metric_policy_violations_rejected(tmp_path: Path) -> None:
    mutations = [
        ("positive_class", 0),
        ("decision_threshold", 0.35),
        ("absolute_comparison_tolerance", 0.01),
        ("fold_std_convention", "sample_ddof_1"),
        ("calibration_method", "isotonic"),
        ("min_required_auroc_gov06", 0.75),
    ]
    for i, (key, val) in enumerate(mutations):
        d = _load_raw_default_dict()
        d["scientific_metrics"][key] = val
        p = _write_yaml(tmp_path / f"metric_{i}.yaml", d)
        with pytest.raises(ConfigurationError) as exc:
            load_development_config(p, project_root=tmp_path)
        assert exc.value.code == ConfigErrorCode.CONFIG_SCHEMA_INVALID


# ---------------------------------------------------------------------------
# I. Artifact and tracking policy
# ---------------------------------------------------------------------------


def test_artifact_and_tracking_violations_rejected(tmp_path: Path) -> None:
    # Escaping artifact root
    d = _load_raw_default_dict()
    d["artifacts"]["local_root"] = "../escape_artifacts"
    with pytest.raises(ConfigurationError) as exc1:
        load_development_config(_write_yaml(tmp_path / "art_esc.yaml", d), project_root=tmp_path)
    assert exc1.value.code == ConfigErrorCode.CONFIG_PATH_ESCAPE

    # Invalid attempt formatting
    d = _load_raw_default_dict()
    d["artifacts"]["layout_template"] = "{campaign_id}/{experiment_id}/attempt"
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "art_fmt.yaml", d), project_root=tmp_path)

    # Unsafe overwrite policy
    d = _load_raw_default_dict()
    d["artifacts"]["allow_silent_overwrite"] = True
    with pytest.raises(ConfigurationError):
        load_development_config(_write_yaml(tmp_path / "art_ovw.yaml", d), project_root=tmp_path)

    # Credentials in tracking URI & invalid URI & auto activation
    for bad_uri in (
        "http://user:secretpass@mlflow.example.com",
        "https://mlflow.example.com?token=abc",
        "file:../outside_mlruns",
        "sqlite:///mlflow.db",
    ):
        d = _load_raw_default_dict()
        d["tracking"]["tracking_uri"] = bad_uri
        with pytest.raises(ConfigurationError) as exc_uri:
            load_development_config(_write_yaml(tmp_path / "trk_uri.yaml", d), project_root=tmp_path)
        assert exc_uri.value.code == ConfigErrorCode.CONFIG_TRACKING_INVALID

    d = _load_raw_default_dict()
    d["tracking"]["active"] = True
    with pytest.raises(ConfigurationError) as exc_act:
        load_development_config(_write_yaml(tmp_path / "trk_act.yaml", d), project_root=tmp_path)
    assert exc_act.value.code == ConfigErrorCode.CONFIG_TRACKING_INVALID

    # Env override attempt rejected cleanly
    cfg = load_development_config(
        _write_yaml(tmp_path / "ok.yaml", _load_raw_default_dict()),
        project_root=tmp_path,
    )
    with pytest.raises(ConfigurationError) as exc_env:
        resolve_future_mlflow_tracking_uri(cfg, env_override="http://evil:5000")
    assert exc_env.value.code == ConfigErrorCode.CONFIG_TRACKING_INVALID

    # Side-effect check: neither artifacts/ nor mlruns/ created in tmp_path
    assert not (tmp_path / "artifacts").exists()
    assert not (tmp_path / "mlruns").exists()


# ---------------------------------------------------------------------------
# J. Isolation and import behavior
# ---------------------------------------------------------------------------


def test_config_package_isolation_and_no_optuna_agent_judge_imports() -> None:
    config_dir = REPO_ROOT / "ml" / "config"
    prohibited_modules = {"optuna", "agent", "judge", "shared", "mlflow"}
    for py_file in sorted(config_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0].lower()
                    assert top not in prohibited_modules, f"Prohibited import {alias.name} in {py_file.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0].lower()
                assert top not in prohibited_modules, f"Prohibited import {node.module} in {py_file.name}"
    assert "optuna" not in sys.modules


def test_resource_limits_and_no_dataset_file_reads_on_repo_config(monkeypatch: pytest.MonkeyPatch) -> None:
    # Verify invalid resource boundaries
    for bad_res in (
        {"default_estimator_n_jobs": 0},
        {"default_estimator_n_jobs": -2},
        {"default_estimator_n_jobs": 33},
        {"max_structural_n_jobs": 64},
        {"gpu_enabled": True},
        {"execution_device": "cuda"},
    ):
        d = _load_raw_default_dict()
        d["resources"].update(bad_res)
        with pytest.MonkeyPatch.context() as mp:
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                tp = Path(td)
                p = _write_yaml(tp / "res.yaml", d)
                with pytest.raises(ConfigurationError) as exc:
                    load_development_config(p, project_root=tp)
                assert exc.value.code == ConfigErrorCode.CONFIG_RESOURCE_INVALID

    # Verify loading the real repo development.yaml never opens train.csv or validation.csv
    real_open = Path.open

    def guarded_open(self: Path, *args, **kwargs):  # type: ignore[no-untyped-def]
        if self.suffix.lower() == ".csv":
            raise AssertionError(f"Configuration loader must not open CSV dataset file: {self.name}")
        return real_open(self, *args, **kwargs)

    # Prepare synthetic dataset path BEFORE monkeypatching Path.open
    with tempfile.TemporaryDirectory() as td:
        syn_root = Path(td)
        syn_csv = syn_root / "data" / "datasets" / "train.csv"
        syn_csv.parent.mkdir(parents=True)
        syn_csv.write_text("patient_id\n", encoding="utf-8")
        syn_cfg_path = _write_yaml(syn_root / "dev.yaml", _load_raw_default_dict())

        monkeypatch.setattr(Path, "open", guarded_open)
        cfg = load_development_config(
            DEFAULT_CONFIG_PATH,
            project_root=REPO_ROOT,
            verify_dataset_exists=False,
        )
        assert cfg.dataset_identity.development_relative_path == "data/datasets/train.csv"

        cfg_syn = load_development_config(
            syn_cfg_path,
            project_root=syn_root,
            verify_dataset_exists=True,
        )
        assert cfg_syn.dataset_identity.development_relative_path == "data/datasets/train.csv"

