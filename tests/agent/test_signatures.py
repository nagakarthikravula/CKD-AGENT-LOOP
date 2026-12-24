"""Stage I2: Canonical scientific experiment signature determinism and exclusion tests."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from types import MappingProxyType

import pytest

from agent.mocks.trainer import build_synthetic_experiment_request
from agent.signatures import canonicalize_active_hyperparameters, compute_experiment_signature


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_signature_determinism_key_order_and_identity_exclusions():
    req1 = build_synthetic_experiment_request(
        campaign_id="camp-a-001",
        run_id="run-001",
        experiment_id="exp-001",
        attempt=1,
        model_type="xgboost",
        optuna_trial_number=0,
    )
    req2 = build_synthetic_experiment_request(
        campaign_id="camp-b-999",
        run_id="run-999",
        experiment_id="exp-999",
        attempt=2,
        model_type="xgboost",
        hyperparameters=dict(reversed(list(req1.hyperparameters.items()))),
        optuna_trial_number=99,
    )
    sig1 = compute_experiment_signature(req1)
    sig2 = compute_experiment_signature(req2)
    assert len(sig1) == 64
    assert sig1 == sig2


def test_signature_numeric_canonicalization_and_distinct_floats():
    hp_int = {"C": 1, "penalty": "l2", "class_weight": None}
    hp_float = {"C": 1.0, "penalty": "l2", "class_weight": None}
    req_int = build_synthetic_experiment_request(
        model_type="logistic_regression",
        hyperparameters=hp_int,
    )
    req_float = build_synthetic_experiment_request(
        model_type="logistic_regression",
        hyperparameters=hp_float,
    )
    assert compute_experiment_signature(req_int) == compute_experiment_signature(req_float)

    # Distinct nearby floats must remain distinct (no tolerance rounding)
    req_f2 = build_synthetic_experiment_request(
        model_type="logistic_regression",
        hyperparameters={"C": 1.000001, "penalty": "l2", "class_weight": None},
    )
    assert compute_experiment_signature(req_float) != compute_experiment_signature(req_f2)

    # MappingProxyType canonicalized cleanly
    canon = canonicalize_active_hyperparameters(
        "logistic_regression",
        MappingProxyType({"penalty": "l1", "C": 2, "class_weight": "balanced"}),
    )
    assert canon == {"C": 2.0, "class_weight": "balanced", "penalty": "l1"}
    assert type(canon["C"]) is float

    # Incomplete or nonfinite or boolean-as-int rejected
    with pytest.raises(ValueError):
        canonicalize_active_hyperparameters("logistic_regression", {"C": True, "penalty": "l2", "class_weight": None})
    with pytest.raises(ValueError):
        canonicalize_active_hyperparameters("logistic_regression", {"C": 1.0, "penalty": "l2"})


def test_signature_sensitive_to_model_dataset_and_split_changes():
    base = build_synthetic_experiment_request(model_type="logistic_regression")
    sig_base = compute_experiment_signature(base)

    diff_ds = base.model_copy(update={"dataset_fingerprint": "e" * 64})
    diff_split = base.model_copy(update={"split_manifest_id": "d" * 64})
    diff_model = build_synthetic_experiment_request(model_type="random_forest")

    assert compute_experiment_signature(diff_ds) != sig_base
    assert compute_experiment_signature(diff_split) != sig_base
    assert compute_experiment_signature(diff_model) != sig_base


def test_signature_cross_process_determinism():
    code = (
        "from agent.mocks.trainer import build_synthetic_experiment_request; "
        "from agent.signatures import compute_experiment_signature; "
        "print(compute_experiment_signature(build_synthetic_experiment_request(model_type='xgboost')))"
    )
    sigs = []
    for seed in ("11", "999999"):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = seed
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        r = subprocess.run(
            [sys.executable, "-B", "-c", code],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        sigs.append(r.stdout.strip())
    assert sigs[0] == sigs[1]
    assert len(sigs[0]) == 64
