from pathlib import Path
import hashlib
import json

import numpy as np
import pandas as pd
import pytest


ROOT = Path(__file__).resolve().parents[1]

OUTPUT = ROOT / "outputs"
REPORTS = ROOT / "reports"

EGFR = "egfr_ml_min_1_73m2"
UACR = "uacr_mg_g"
SCR = "serum_creatinine_mg_dl"
TARGET = "kidney_marker_abnormal"

SPLITS = ["train", "validation", "test"]


# ==========================================
# DATASET FIXTURES
# ==========================================

@pytest.fixture(scope="session")
def baseline():

    return pd.read_csv(
        OUTPUT / "phase_06"
        / "synthetic_baseline.csv"
    )


@pytest.fixture(scope="session")
def longitudinal():

    return pd.read_csv(
        OUTPUT / "phase_07"
        / "synthetic_longitudinal.csv"
    )


@pytest.fixture(scope="session")
def labels():

    return pd.read_csv(
        OUTPUT / "phase_07"
        / "future_outcome_labels.csv"
    )


@pytest.fixture(scope="session")
def manifest():

    return pd.read_csv(
        OUTPUT / "phase_09"
        / "synthetic_patient_split_manifest.csv"
    )


@pytest.fixture(scope="session")
def schema():

    with open(
        OUTPUT / "phase_09"
        / "ml_feature_target_schema.json"
    ) as file:

        return json.load(file)


# ==========================================
# 1. REAL DATA TESTS
# ==========================================

def test_uci_record_count():

    df = pd.read_csv(
        OUTPUT / "phase_02"
        / "uci_cleaned.csv"
    )

    assert len(df) == 400

    assert df["ckd_label"].notna().all()

    assert df["ckd_label"].sum() == 250


def test_nhanes_cohort_count():

    df = pd.read_csv(
        OUTPUT / "phase_02"
        / "nhanes_kidney_cohort.csv"
    )

    assert len(df) == 8038

    assert df["participant_id"].is_unique

    assert (df["age_years"] >= 18).all()


def test_real_split_counts():

    expected = {
        "train": 5626,
        "validation": 1206,
        "test": 1206
    }

    for split, count in expected.items():

        df = pd.read_csv(
            OUTPUT / "phase_03"
            / f"real_{split}.csv"
        )

        assert len(df) == count


def test_real_patient_isolation():

    ids = {}

    for split in SPLITS:

        df = pd.read_csv(
            OUTPUT / "phase_03"
            / f"real_{split}.csv"
        )

        assert df["participant_id"].is_unique

        ids[split] = set(df["participant_id"])

    assert not ids["train"] & ids["validation"]

    assert not ids["train"] & ids["test"]

    assert not ids["validation"] & ids["test"]

    cohort = pd.read_csv(
        OUTPUT / "phase_02"
        / "nhanes_kidney_cohort.csv"
    )

    assert set.union(*ids.values()) == set(
        cohort["participant_id"]
    )


# ==========================================
# 2. GAUSSIAN COPULA TESTS
# ==========================================

def test_copula_model():

    path = (
        OUTPUT / "phase_05" / "models"
        / "gaussian_copula_model.npz"
    )

    with np.load(path, allow_pickle=False) as model:

        correlation = model["correlation"]

        assert correlation.shape == (17, 17)

        assert np.isfinite(correlation).all()

        assert np.allclose(
            correlation,
            correlation.T
        )

        assert np.allclose(
            np.diag(correlation),
            1
        )

        assert np.linalg.eigvalsh(
            correlation
        ).min() > 0

        np.linalg.cholesky(correlation)


# ==========================================
# 3. SYNTHETIC BASELINE TESTS
# ==========================================

def test_synthetic_record_count(baseline):

    assert len(baseline) == 10000


def test_synthetic_unique_ids(baseline):

    assert baseline["patient_id"].is_unique

    assert baseline["patient_id"].str.startswith(
        "SYN_"
    ).all()


def test_synthetic_missing_values(baseline):

    assert baseline.isna().sum().sum() == 0


def test_synthetic_finite_values(baseline):

    numeric = baseline.select_dtypes(
        include=[np.number]
    )

    assert np.isfinite(
        numeric.to_numpy()
    ).all()


def test_synthetic_age(baseline):

    assert baseline["age_years"].between(
        18, 80
    ).all()


def test_synthetic_categories(baseline):

    assert baseline["sex"].isin(
        ["male", "female"]
    ).all()

    for feature in [
        "hypertension_history",
        "diabetes_history"
    ]:

        assert baseline[feature].isin(
            [0, 1]
        ).all()


def test_synthetic_bp_consistency(baseline):

    assert (
        baseline["systolic_bp_mmhg"]
        > baseline["diastolic_bp_mmhg"]
    ).all()


def test_synthetic_marker_definition(baseline):

    expected = (
        (baseline[EGFR] < 60)
        | (baseline[UACR] >= 30)
    ).astype(int)

    assert (
        baseline[TARGET] == expected
    ).all()


# ==========================================
# 4. LONGITUDINAL TESTS
# ==========================================

def test_longitudinal_record_count(longitudinal):

    assert len(longitudinal) == 50000

    assert longitudinal["patient_id"].nunique() == 10000


def test_five_visits_per_patient(longitudinal):

    counts = longitudinal.groupby(
        "patient_id"
    ).size()

    assert (counts == 5).all()


def test_visit_schedule(longitudinal):

    schedules = (
        longitudinal.sort_values("month")
        .groupby("patient_id")["month"]
        .apply(tuple)
    )

    assert schedules.apply(
        lambda x: x == (0, 6, 12, 18, 24)
    ).all()


def test_unique_patient_month(longitudinal):

    assert not longitudinal.duplicated(
        ["patient_id", "month"]
    ).any()


def test_fixed_patient_characteristics(longitudinal):

    for feature in [
        "sex",
        "diabetes_history",
        "hypertension_history"
    ]:

        counts = longitudinal.groupby(
            "patient_id"
        )[feature].nunique()

        assert (counts == 1).all()


@pytest.mark.parametrize(
    "dataset_name",
    ["baseline", "longitudinal"]
)
def test_egfr_formula(request, dataset_name):

    df = request.getfixturevalue(dataset_name)

    female = df["sex"] == "female"

    kappa = np.where(female, 0.7, 0.9)

    alpha = np.where(
        female, -0.241, -0.302
    )

    factor = np.where(
        female, 1.012, 1.0
    )

    ratio = df[SCR] / kappa

    expected = (
        142
        * np.minimum(ratio, 1) ** alpha
        * np.maximum(ratio, 1) ** (-1.2)
        * 0.9938 ** df["age_years"]
        * factor
    )

    assert np.allclose(
        df[EGFR],
        expected,
        atol=0.0001,
        rtol=0
    )


@pytest.mark.parametrize(
    "dataset_name",
    ["baseline", "longitudinal"]
)
def test_uacr_formula(request, dataset_name):

    df = request.getfixturevalue(dataset_name)

    expected = (
        df["urine_albumin_ug_ml"]
        / df["urine_creatinine_mg_dl"]
        * 100
    )

    assert np.allclose(
        df[UACR],
        expected,
        atol=0.0001,
        rtol=0
    )


# ==========================================
# 5. FUTURE LABEL TESTS
# ==========================================

def test_future_label_counts(labels):

    assert labels["next_visit_egfr"].notna().sum() == 40000

    assert labels["egfr_12_months_ahead"].notna().sum() == 30000


def test_future_label_alignment(longitudinal, labels):

    df = longitudinal.sort_values(
        ["patient_id", "month"]
    ).reset_index(drop=True)

    merged = df.merge(
        labels,
        on=["patient_id", "month"],
        validate="one_to_one"
    )

    assert len(merged) == len(df)

    grouped = merged.groupby("patient_id")

    expected_next = grouped[EGFR].shift(-1)

    expected_12m = grouped[EGFR].shift(-2)

    assert np.allclose(
        merged["next_visit_egfr"],
        expected_next,
        equal_nan=True
    )

    assert np.allclose(
        merged["egfr_12_months_ahead"],
        expected_12m,
        equal_nan=True
    )


# ==========================================
# 6. SYNTHETIC SPLIT TESTS
# ==========================================

def test_synthetic_split_counts(manifest):

    assert manifest["patient_id"].is_unique

    assert manifest["split"].value_counts().to_dict() == {
        "train": 7000,
        "validation": 1500,
        "test": 1500
    }


def test_manifest_patient_coverage(manifest, baseline):

    assert set(manifest["patient_id"]) == set(
        baseline["patient_id"]
    )


def test_ml_dataset_patient_isolation(manifest):

    expected = {
        split: set(
            manifest.loc[
                manifest["split"] == split,
                "patient_id"
            ]
        )
        for split in SPLITS
    }

    for phase in ["phase_09", "phase_09b"]:

        for folder in (OUTPUT / phase).iterdir():

            if not folder.is_dir():
                continue

            if folder.name == "real_baseline_screening":
                continue

            for split in SPLITS:

                df = pd.read_csv(
                    folder / f"{split}.csv"
                )

                assert set(df["patient_id"]) == expected[split]


# ==========================================
# 7. FEATURE LEAKAGE TESTS
# ==========================================

def test_baseline_feature_leakage(schema):

    features = set(
        schema["baseline_screening"]["features"]
    )

    forbidden = {
        TARGET,
        EGFR,
        UACR,
        SCR,
        "urine_albumin_ug_ml",
        "urine_creatinine_mg_dl",
        "patient_id",
        "participant_id"
    }

    assert not features & forbidden


def test_future_feature_leakage(schema, labels):

    features = set(
        schema["longitudinal_prediction"]["features"]
    )

    future_columns = set(labels.columns) - {
        "patient_id",
        "month"
    }

    assert not features & future_columns

    assert "patient_id" not in features

    assert "participant_id" not in features


# ==========================================
# 8. DATASET INVENTORY TESTS
# ==========================================

@pytest.mark.parametrize(
    "inventory_file, expected_count",
    [
        ("09_ml_dataset_inventory.csv", 21),
        ("09b_dataset_inventory.csv", 18)
    ]
)
def test_dataset_inventory(inventory_file, expected_count):

    inventory = pd.read_csv(
        REPORTS / inventory_file
    )

    assert len(inventory) == expected_count

    assert inventory["file"].is_unique

    for row in inventory.itertuples(index=False):

        path = ROOT / row.file

        assert path.is_file()

        df = pd.read_csv(path)

        assert len(df) == row.records

        actual_hash = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()

        assert actual_hash == row.sha256

        if hasattr(row, "target"):

            assert df[row.target].notna().all()

        else:

            assert df[row.task].notna().all()


# ==========================================
# 9. QUALITY REPORT TESTS
# ==========================================

def test_quality_gates():

    with open(
        REPORTS / "08_quality_report.json"
    ) as file:

        report = json.load(file)

    assert report["quality_gates_passed"] == 9

    assert all(
        report["quality_gates"].values()
    )

    assert report["status"] == "POC_QUALITY_GATES_PASSED"


def test_no_holdout_used_for_generation():

    for filename in [
        "05_copula_model_report.json",
        "08_quality_report.json"
    ]:

        with open(REPORTS / filename) as file:

            report = json.load(file)

        assert report["validation_data_used"] is False

        assert report["test_data_used"] is False


# ==========================================
# 10. TARGET READINESS TESTS
# ==========================================

def test_decline_target_readiness():

    readiness = pd.read_csv(
        REPORTS / "09b_dataset_readiness.csv"
    ).set_index("target")

    ready_targets = [
        "simulated_decline_5pct_12m",
        "simulated_decline_10pct_12m",
        "simulated_decline_20pct_24m"
    ]

    insufficient_targets = [
        "simulated_decline_15pct_12m",
        "simulated_decline_20pct_12m"
    ]

    for target in ready_targets:

        assert readiness.loc[
            target, "status"
        ] == "POC_EXPERIMENT_CANDIDATE"

    for target in insufficient_targets:

        assert readiness.loc[
            target, "status"
        ] == "INSUFFICIENT_CLASS_SUPPORT"


def test_original_decline_target_preserved():

    for split in SPLITS:

        original = pd.read_csv(
            OUTPUT / "phase_09"
            / "twelve_month_decline_classification"
            / f"{split}.csv"
        )

        refined = pd.read_csv(
            OUTPUT / "phase_09b"
            / "simulated_decline_20pct_12m"
            / f"{split}.csv"
        )

        merged = original.merge(
            refined,
            on=["patient_id", "month"],
            validate="one_to_one"
        )

        assert len(merged) == len(original) == len(refined)

        assert (
            merged["simulated_12m_decline_20pct"]
            == merged["simulated_decline_20pct_12m"]
        ).all()