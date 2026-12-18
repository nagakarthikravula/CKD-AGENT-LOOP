
"""Canonical ML-facing shared contract constants.

Production Judge policies are intentionally excluded.
"""

from typing import Final


# Contract and dataset versions
SCHEMA_VERSION: Final[str] = "1.0.0"
DATASET_VERSION: Final[str] = "V2"
FEATURE_SCHEMA_VERSION: Final[str] = "2.0"

# Feature and preprocessing configuration
FEATURE_BUNDLE: Final[str] = "full_v2"
PREPROCESSING_PROFILE: Final[str] = "default_v2"

# Independently versioned protocols
EVALUATION_PROTOCOL_VERSION: Final[str] = (
    "v2-sgkf5-dev-1.0"
)
TRAINING_PROTOCOL_VERSION: Final[str] = (
    "v2-train-pipeline-1.0"
)

# Fixed development evaluation settings
RANDOM_SEED: Final[int] = 42
CV_FOLDS: Final[int] = 5
CALIBRATION_METHOD: Final[str] = "none"
DECISION_THRESHOLD: Final[float] = 0.5

# Optimization objective
OPTIMIZATION_OBJECTIVE: Final[str] = "cv_metrics.auroc"
OPTIMIZATION_DIRECTION: Final[str] = "maximize"

# Supported version registries
SUPPORTED_CONTRACT_SCHEMA_VERSIONS: Final[tuple[str, ...]] = (
    SCHEMA_VERSION,
)
SUPPORTED_EVALUATION_PROTOCOL_VERSIONS: Final[tuple[str, ...]] = (
    EVALUATION_PROTOCOL_VERSION,
)
SUPPORTED_TRAINING_PROTOCOL_VERSIONS: Final[tuple[str, ...]] = (
    TRAINING_PROTOCOL_VERSION,
)

# Provisional mathematical consistency tolerance.
# This is not a champion-ranking tolerance.
METRIC_ABS_TOLERANCE: Final[float] = 1e-6

# Supported model identifiers
DUMMY_MODEL: Final[str] = "dummy_prior"

SUPPORTED_MODELS: Final[frozenset[str]] = frozenset({
    DUMMY_MODEL,
    "logistic_regression",
    "random_forest",
    "xgboost",
})

OPTIMIZABLE_MODELS: Final[frozenset[str]] = (
    SUPPORTED_MODELS - {DUMMY_MODEL}
)

# Attempt and runtime parallelism policy limits (M1-M2-015 / M1-M2-016)
MAX_GENERAL_ATTEMPT: Final[int] = 10_000
MAX_ACTIVE_CAMPAIGN_ATTEMPT: Final[int] = 2
INITIAL_TRUSTED_RUNTIME_N_JOBS: Final[int] = 2

# Candidate execution status
CANDIDATE_STATUSES: Final[frozenset[str]] = frozenset({
    "SUCCESS",
    "FAILED",
})

# Portable identifier constraints
MIN_IDENTIFIER_LENGTH: Final[int] = 2
MAX_IDENTIFIER_LENGTH: Final[int] = 128

WINDOWS_RESERVED_NAMES: Final[frozenset[str]] = (
    frozenset({
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    })
)

# Artifact filenames
PIPELINE_FILENAME: Final[str] = "pipeline.joblib"
MANIFEST_FILENAME: Final[str] = "manifest.json"
PROVENANCE_FILENAME: Final[str] = "provenance.json"
METRICS_FILENAME: Final[str] = "metrics.json"

ARTIFACT_FILENAMES: Final[frozenset[str]] = frozenset({
    PIPELINE_FILENAME,
    MANIFEST_FILENAME,
    PROVENANCE_FILENAME,
    METRICS_FILENAME,
})

# Parameters controlled by trusted runtime or fixed protocol.
# These must not be supplied as Agent search parameters.
PROTECTED_HYPERPARAMETERS: Final[frozenset[str]] = (
    frozenset({
        "n_jobs",
        "nthread",
        "num_threads",
        "random_state",
        "random_seed",
        "seed",
        "device",
        "gpu_id",
        "tree_method",
        "objective",
        "eval_metric",
        "verbosity",
        "verbose",
        "max_iter",
        "solver",
        "bootstrap",
    })
)

# Exact 37 authorized V2 predictors (reports/ml/phase1/feature_manifest.json)
AUTHORIZED_V2_PREDICTORS: Final[tuple[str, ...]] = (
    "age_years",
    "bmi_kg_m2",
    "bun_mg_dl",
    "diabetes_history",
    "diastolic_bp_mmhg",
    "egfr_change_12m",
    "egfr_change_6m",
    "egfr_max",
    "egfr_mean",
    "egfr_min",
    "egfr_slope_per_year",
    "egfr_std",
    "glucose_mg_dl",
    "hba1c_pct",
    "history_duration_months",
    "hypertension_history",
    "kidney_marker_abnormal",
    "latest_egfr",
    "latest_uacr",
    "mean_diastolic_bp",
    "mean_glucose",
    "mean_hba1c",
    "mean_systolic_bp",
    "months_since_last_visit",
    "potassium_mmol_l",
    "serum_albumin_g_dl",
    "serum_creatinine_mg_dl",
    "sex",
    "sodium_mmol_l",
    "systolic_bp_mmhg",
    "uacr_max",
    "uacr_mean",
    "uacr_slope_per_year",
    "uric_acid_mg_dl",
    "urine_albumin_ug_ml",
    "urine_creatinine_mg_dl",
    "visit_count",
)

METADATA_COLUMNS: Final[frozenset[str]] = frozenset({
    "landmark_id",
    "patient_id",
    "prediction_month",
    "split",
})

PROHIBITED_TARGET_AND_FUTURE_COLUMNS: Final[frozenset[str]] = frozenset({
    "simulated_decline_5pct_12m",
    "simulated_decline_10pct_12m",
    "simulated_decline_15pct_12m",
    "simulated_decline_20pct_12m",
    "future_egfr_change_12m",
})

# Explicit allowlist for StructuredError.safe_context keys
SAFE_ERROR_CONTEXT_KEYS: Final[frozenset[str]] = frozenset({
    "attempt",
    "campaign_id",
    "column_name",
    "dataset_version",
    "duration_seconds",
    "error_detail_code",
    "evaluation_protocol_version",
    "exit_code",
    "expected_count",
    "expected_dataset_version",
    "expected_version",
    "experiment_id",
    "feature_bundle",
    "feature_schema_version",
    "field_name",
    "fingerprint_matched",
    "fold_index",
    "max_retries",
    "missing_column_count",
    "mlflow_status_code",
    "model_type",
    "observed_count",
    "observed_dataset_version",
    "observed_version",
    "parameter_name",
    "preprocessing_profile",
    "retry_attempt",
    "run_id",
    "sample_count",
    "schema_version",
    "split_manifest_id",
    "stage",
    "training_protocol_version",
})
