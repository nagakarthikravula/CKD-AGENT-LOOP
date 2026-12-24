
from datetime import datetime, timedelta, timezone
import pytest

from shared.validators import (
    build_artifact_uri,
    strict_mapping_equal,
    strict_scalar_equal,
    validate_artifact_uri,
    validate_attempt,
    validate_finite_number,
    validate_git_commit,
    validate_identifier,
    validate_mlflow_run_id,
    validate_protocol_version,
    validate_requested_hyperparameters,
    validate_sha256,
    validate_strict_int,
    validate_utc_datetime,
)


@pytest.mark.parametrize(
    "value",
    ["campaign-001", "run_42", "experiment-001", "AB"],
)
def test_valid_identifier(value):
    assert validate_identifier(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "",
        "a",
        ".hidden",
        "-dash",
        "../escape",
        "..\\escape",
        "a/b",
        "a\\b",
        "bad space",
        "CON",
        "con",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "LPT9",
        "trailing-dot.",
        "valid-id\n",
        "valid-id\r",
        "valid-id\t",
        "valid-id ",
        " valid-id",
        "valid\nid",
        "exp\x00id",
        "a" * 129,
        None,
        123,
        True,
    ],
)
def test_invalid_identifier(value):
    with pytest.raises(ValueError):
        validate_identifier(value)


def test_valid_sha256():
    assert validate_sha256("a" * 64) == "a" * 64


@pytest.mark.parametrize(
    "value",
    [
        "a" * 63,
        "a" * 65,
        "A" * 64,
        "z" * 64,
        "a" * 64 + "\n",
        "a" * 64 + "\r\n",
        "a" * 64 + " ",
        "\t" + "a" * 64,
        "a" * 63 + "g",
        None,
        123,
    ],
)
def test_invalid_sha256(value):
    with pytest.raises(ValueError):
        validate_sha256(value)


@pytest.mark.parametrize("value", [1, 2, 8])
def test_valid_strict_integer(value):
    assert validate_strict_int(
        value,
        minimum=1,
        maximum=8,
    ) == value


@pytest.mark.parametrize(
    "value",
    [True, False, "2", 1.5, 0, -1, 9, None],
)
def test_invalid_strict_integer(value):
    with pytest.raises(ValueError):
        validate_strict_int(
            value,
            minimum=1,
            maximum=8,
        )


@pytest.mark.parametrize("value", [0, 0.5, 1])
def test_valid_finite_number(value):
    assert validate_finite_number(
        value,
        minimum=0,
        maximum=1,
    ) == float(value)


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        True,
        "0.5",
        None,
        -0.1,
        1.1,
        10 ** 1000,
    ],
)
def test_invalid_finite_number(value):
    with pytest.raises(ValueError):
        validate_finite_number(
            value,
            minimum=0,
            maximum=1,
        )


@pytest.mark.parametrize("value", [1, 2, 1000])
def test_valid_attempt(value):
    assert validate_attempt(value) == value


@pytest.mark.parametrize(
    "value",
    [0, -1, True, 1.0, "1", None],
)
def test_invalid_attempt(value):
    with pytest.raises(ValueError):
        validate_attempt(value)


def test_canonical_artifact_uri():
    assert build_artifact_uri(
        campaign_id="campaign-001",
        experiment_id="experiment-001",
        attempt=1,
        filename="pipeline.joblib",
    ) == (
        "campaign-001/experiment-001/"
        "attempt_001/pipeline.joblib"
    )


def test_attempt_width_is_minimum_three_digits():
    assert build_artifact_uri(
        campaign_id="campaign-001",
        experiment_id="experiment-001",
        attempt=1000,
        filename="pipeline.joblib",
    ).endswith("/attempt_1000/pipeline.joblib")


def test_valid_artifact_uri():
    uri = (
        "campaign-001/experiment-001/"
        "attempt_001/pipeline.joblib"
    )

    assert validate_artifact_uri(
        uri,
        campaign_id="campaign-001",
        experiment_id="experiment-001",
        attempt=1,
        filename="pipeline.joblib",
    ) == uri


@pytest.mark.parametrize(
    "uri",
    [
        "../secret/pipeline.joblib",
        "/etc/passwd",
        "C:\\artifacts\\pipeline.joblib",
        "file:///C:/artifacts/pipeline.joblib",
        "mlflow-artifacts://host/pipeline.joblib",
        "artifacts/campaign-001/experiment-001/attempt_001/pipeline.joblib",
        "wrong-campaign/experiment-001/attempt_001/pipeline.joblib",
        "campaign-001/wrong-experiment/attempt_001/pipeline.joblib",
        "campaign-001/experiment-001/attempt_002/pipeline.joblib",
        "campaign-001/experiment-001/attempt_001/wrong.pkl",
        "campaign-001/experiment-001/attempt_001/%2e%2e/pipeline.joblib",
        "campaign-001\\experiment-001\\attempt_001\\pipeline.joblib",
        None,
    ],
)
def test_invalid_artifact_uri(uri):
    with pytest.raises(ValueError):
        validate_artifact_uri(
            uri,
            campaign_id="campaign-001",
            experiment_id="experiment-001",
            attempt=1,
            filename="pipeline.joblib",
        )


def test_invalid_artifact_filename():
    with pytest.raises(ValueError):
        build_artifact_uri(
            campaign_id="campaign-001",
            experiment_id="experiment-001",
            attempt=1,
            filename="../secret.joblib",
        )


@pytest.mark.parametrize(
    "key",
    [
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
        "solver",
        "max_iter",
    ],
)
def test_protected_hyperparameter_rejected(key):
    with pytest.raises(ValueError):
        validate_requested_hyperparameters({key: 2})


@pytest.mark.parametrize(
    "value",
    [
        None,
        [],
        {"C": [1, 2]},
        {"C": {"nested": 1}},
        {"C": float("nan")},
        {"C": float("inf")},
        {1: "invalid-key"},
        {"": 1},
    ],
)
def test_invalid_hyperparameter_mapping(value):
    with pytest.raises(ValueError):
        validate_requested_hyperparameters(value)


def test_parameter_mapping_defensive_copy():
    original = {"C": 1.0, "penalty": "l2"}
    validated = validate_requested_hyperparameters(original)

    original["C"] = 999.0

    assert validated["C"] == 1.0
    assert validated is not original


@pytest.mark.parametrize(
    "value",
    ["mlflow_run_001", "a", "A123-xyz_9", "0" * 32],
)
def test_valid_mlflow_run_id(value):
    assert validate_mlflow_run_id(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "",
        "run.with.dot",
        "run/slash",
        "run\\backslash",
        "run space",
        "run\n",
        "a" * 129,
        None,
        123,
    ],
)
def test_invalid_mlflow_run_id(value):
    with pytest.raises(ValueError):
        validate_mlflow_run_id(value)


@pytest.mark.parametrize("value", ["910b0b9", "47c005ff9de6c48952b02f59b0c77e4ea696398e"])
def test_valid_git_commit(value):
    assert validate_git_commit(value) == value


@pytest.mark.parametrize(
    "value",
    ["123456", "910B0B9", "910b0b9\n", "zzzzzzz", "a" * 41, None, 123],
)
def test_invalid_git_commit(value):
    with pytest.raises(ValueError):
        validate_git_commit(value)


def test_validate_protocol_version_positive_and_negative():
    assert validate_protocol_version(
        "1.0.0",
        field_name="schema_version",
        supported_versions=("1.0.0",),
    ) == "1.0.0"
    for bad in ("2.0.0", "1.0.0\n", "1.0.0 ", None, 100):
        with pytest.raises(ValueError):
            validate_protocol_version(
                bad,
                field_name="schema_version",
                supported_versions=("1.0.0",),
            )


def test_validate_utc_datetime():
    dt = datetime(2026, 12, 16, 6, 0, tzinfo=timezone.utc)
    assert validate_utc_datetime(dt) == dt

    with pytest.raises(ValueError):
        validate_utc_datetime(datetime(2026, 12, 16, 6, 0))
    with pytest.raises(ValueError):
        validate_utc_datetime(datetime(2026, 12, 16, 6, 0, tzinfo=timezone(timedelta(hours=5))))


def test_strict_scalar_and_mapping_equality_rejects_bool_int_aliasing():
    assert strict_scalar_equal(1, 1) is True
    assert strict_scalar_equal(True, 1) is False
    assert strict_scalar_equal(False, 0) is False
    assert strict_scalar_equal(1, 1.0) is False
    assert strict_mapping_equal({"max_depth": 1}, {"max_depth": True}) is False
    assert strict_mapping_equal({"C": 1.0, "penalty": "l2"}, {"penalty": "l2", "C": 1.0}) is True


@pytest.mark.parametrize(
    "value",
    ["NUL.json", "aux.yaml", "COM9.log", "lpt1.model", "PRN.txt"],
)
def test_windows_reserved_stem_with_extension_rejected(value):
    with pytest.raises(ValueError):
        validate_identifier(value)
