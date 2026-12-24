
from shared import constants as c


def test_contract_version():
    assert c.SCHEMA_VERSION == "1.0.0"


def test_dataset_configuration():
    assert c.DATASET_VERSION == "V2"
    assert c.FEATURE_SCHEMA_VERSION == "2.0"
    assert c.FEATURE_BUNDLE == "full_v2"
    assert c.PREPROCESSING_PROFILE == "default_v2"


def test_protocol_versions():
    assert c.EVALUATION_PROTOCOL_VERSION == "v2-sgkf5-dev-1.0"
    assert c.TRAINING_PROTOCOL_VERSION == "v2-train-pipeline-1.0"


def test_fixed_evaluation_configuration():
    assert c.CV_FOLDS == 5
    assert c.RANDOM_SEED == 42
    assert c.CALIBRATION_METHOD == "none"
    assert c.DECISION_THRESHOLD == 0.5


def test_optimization_objective():
    assert c.OPTIMIZATION_OBJECTIVE == "cv_metrics.auroc"
    assert c.OPTIMIZATION_DIRECTION == "maximize"
    assert c.METRIC_ABS_TOLERANCE == 1e-6


def test_authorized_v2_predictors():
    assert len(c.AUTHORIZED_V2_PREDICTORS) == 37
    assert len(set(c.AUTHORIZED_V2_PREDICTORS)) == 37
    assert set(c.AUTHORIZED_V2_PREDICTORS).isdisjoint(c.METADATA_COLUMNS)
    assert set(c.AUTHORIZED_V2_PREDICTORS).isdisjoint(
        c.PROHIBITED_TARGET_AND_FUTURE_COLUMNS
    )


def test_supported_models():
    assert c.SUPPORTED_MODELS == frozenset({
        "dummy_prior",
        "logistic_regression",
        "random_forest",
        "xgboost",
    })


def test_dummy_excluded_from_optimization():
    assert c.DUMMY_MODEL in c.SUPPORTED_MODELS
    assert c.DUMMY_MODEL not in c.OPTIMIZABLE_MODELS


def test_model_collections_are_immutable():
    assert isinstance(c.SUPPORTED_MODELS, frozenset)
    assert isinstance(c.OPTIMIZABLE_MODELS, frozenset)


def test_protected_parameters():
    assert {
        "n_jobs",
        "random_state",
        "device",
        "solver",
        "max_iter",
    }.issubset(c.PROTECTED_HYPERPARAMETERS)


def test_artifact_filenames():
    assert c.ARTIFACT_FILENAMES == frozenset({
        "pipeline.joblib",
        "manifest.json",
        "provenance.json",
        "metrics.json",
    })
