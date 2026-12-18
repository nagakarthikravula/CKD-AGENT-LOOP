# Phase 3 Configuration Architecture

> **Status**: Member 1 local development configuration ONLY. Not an authoritative shared contract (`shared/schemas.py` remains unapproved) and not a runtime authorization token.

---

## 1. Module Layout

```text
E:\CKD_AGENT_LOOP\
├── configs/
│   └── ml/
│       └── development.yaml          # Provisional V2 development configuration
├── ml/
│   ├── __init__.py                   # Protected Phase 2.1 package root (unchanged)
│   ├── contracts_proposal.py         # Protected Phase 2.1 shared-contract proposal (unchanged)
│   └── config/
│       ├── __init__.py               # Public Phase 3 config exports
│       ├── errors.py                 # 14-code sanitized configuration error taxonomy
│       ├── path_policy.py            # Development dataset & artifact path safeguards
│       ├── schemas.py                # Strict Pydantic V2 immutable configuration models
│       └── loader.py                 # Fail-closed UTF-8 / YAML parser & validator
├── scripts/
│   └── verify_ml_environment.py      # Non-invasive environment & config verification CLI
└── tests/
    ├── test_phase3_config.py         # Schema, YAML, scope, domain, isolation tests
    ├── test_phase3_path_policy.py    # Traversal, UNC, ADS, junction, collision tests
    └── test_phase3_environment.py    # Dependency, lockfile, and verify CLI tests
```

Rationale: Placing the Phase 3 configuration under `ml/config/` avoids modifying protected Phase 2.1 files (`ml/__init__.py`, `ml/contracts_proposal.py`) and keeps configuration completely isolated from Agent and Judge runtime modules.

---

## 2. Configuration Sections (`configs/ml/development.yaml`)

| Section | Model Class | Key Responsibilities & Provisional Status |
|---|---|---|
| `config_identity` | `ConfigIdentityConfig` | Identifies `m1-dev-v2-phase3`, version `3.0.0-dev`, status `PROVISIONAL_DEVELOPMENT_ONLY` |
| `execution_policy` | `DevelopmentExecutionPolicyConfig` | Enforces `operation_scope="DEVELOPMENT_TRAINING"`, `training_execution_enabled=False`, forbids validation/restricted/production/judge/champion flags, rejects caller-supplied `authorized` keys |
| `dataset_identity` | `DatasetIdentityConfig` | Binds V2 development dataset (`data/datasets/train.csv`, SHA-256 `f461473d...`, 21,000 rows, 7,000 patients, 3 landmarks `{0,6,12}`, 42 cols, 37 predictors, 5,305 pos / 15,695 neg, `clinical_validation=False`); marks Phase 4 fingerprint & Phase 5 split manifest pending |
| `feature_target_policy` | `FeatureTargetPolicyConfig` | Enforces exact 37 verified V2 predictors (including `mean_hba1c`, rejecting `mean_hba1c_pct`), provisional `full_v2` bundle (`schema 2.0`), primary target `simulated_decline_5pct_12m`, and disjoint metadata/optional-target exclusions |
| `cross_validation` | `CrossValidationConfig` | Enforces `StratifiedGroupKFold`, `n_splits=5`, `grouping_key="patient_id"`, `random_seed=42`, `v2-sgkf5-dev-1.0`, `v2-train-pipeline-1.0`, provisional `shuffle=True` (pending Phase 5), and leakage prohibitions |
| `preprocessing` | `PreprocessingConfig` | Enforces provisional `default_v2` profile, `fit_scope="TRAINING_FOLD_ONLY"`, median imputation, `OneHotEncoder` for `sex` (`female`, `male`, unknown=`ignore`), and fold-local constant-feature handling (`FOLD_LOCAL_PENDING_PHASE5`) |
| `model_search_domains` | `ModelSearchDomainsConfig` | Represents provisional active search domains, fixed parameters, and runtime-resolved `n_jobs` separately for `dummy_prior`, `logistic_regression`, `random_forest`, and CPU-only `xgboost` |
| `scientific_metrics` | `ScientificMetricsConfig` | Enforces positive class `1`, threshold `0.5` (`>=`), `1e-6` abs / `0.0` rel tolerance, `ddof=0` fold std, 11 required metrics, explicit undefined-metric policy (including all-positive AP `1.0`), `calibration_method="none"`, and excludes unapproved `GOV-06` thresholds |
| `resources` | `ResourcesConfig` | Enforces `random_seed=42`, `default_estimator_n_jobs=2`, `max_structural_n_jobs=32`, CPU-only (`gpu_enabled=False`), and `trusted_runtime_authorization_required=True` |
| `artifacts` | `ArtifactPolicyConfig` | Enforces `artifacts` namespace root (`resolve_artifact_root_path`), exact `{campaign_id}/{experiment_id}/attempt_{attempt:03d}` template (`M1-P3-002`, `M1-P3-003`), 4 expected files, `allow_silent_overwrite=False`, `create_directories_on_load=False` |
| `tracking` | `TrackingPolicyConfig` | Enforces `tracking_state="INACTIVE_PHASE3"`, `active=False`, `experiment_name="CKD_AGENT_LOOP_V2"`, safe local `file:./mlruns` (rejecting protected project namespaces), no auto-create/network/credentials/env override |

---

## 3. Security, Immutability, and Loader Controls

- **Strict Safe YAML Parsing (`ml/config/loader.py`)**: Enforces UTF-8 decoding, 256 KiB size limit, depth limit (16), and node count limit (2000) **iteratively during the parser-event pass before `yaml.compose()`** (`M1-P3-006`, preventing `RecursionError` without raising `sys.getrecursionlimit()`), plus zero custom YAML tags, zero anchors/aliases, and duplicate key rejection (`CONFIG_DUPLICATE_KEY`).
- **Exact Model & Artifact Policy (`M1-P3-002`, `M1-P3-004`, `M1-P3-005`)**: Enforces exact per-model `active_domain`, `fixed_parameters` (with strict non-bool numeric typing), and `runtime_resolved_parameters` inventories, plus exact `artifacts.layout_template` structure. Note: validating `layout_template` in Phase 3 does **not** replace Phase 8/10 runtime validation of `campaign_id`, `experiment_id`, and `attempt` values.
- **Immutability**: All schema classes use `ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, str_strip_whitespace=False, frozen=True)`. Sequence fields normalize to `tuple` and domain mappings wrap in `MappingProxyType`, preventing in-place mutation after load.
- **Residual Limitation**: Deep immutability relies on `MappingProxyType` and `tuple` at load time; any future caller constructing schema instances directly in Python must still pass through `DevelopmentConfig.model_validate()` before Phase 8 execution, and runtime authorization must be established independently of configuration.
