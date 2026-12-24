from pathlib import Path
import pandas as pd
import numpy as np
import json
import hashlib

from sklearn.model_selection import train_test_split


# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

OUTPUT = ROOT / "outputs" / "phase_09"
REPORTS = ROOT / "reports"

OUTPUT.mkdir(parents=True, exist_ok=True)

SEED = 42

TARGET = "kidney_marker_abnormal"
EGFR = "egfr_ml_min_1_73m2"
UACR = "uacr_mg_g"

print("=" * 60)
print("PHASE 9 - ML DATASET PREPARATION")
print("=" * 60)


# 2. Load input datasets

baseline = pd.read_csv(
    ROOT / "outputs" / "phase_06"
    / "synthetic_baseline.csv"
)

longitudinal = pd.read_csv(
    ROOT / "outputs" / "phase_07"
    / "synthetic_longitudinal.csv"
)

labels = pd.read_csv(
    ROOT / "outputs" / "phase_07"
    / "future_outcome_labels.csv"
)

with open(
    REPORTS / "08_quality_report.json"
) as file:

    quality = json.load(file)

assert quality["status"] == "POC_QUALITY_GATES_PASSED"

assert baseline["patient_id"].is_unique

print("\nSynthetic patients:", len(baseline))
print("Longitudinal records:", len(longitudinal))
print("Phase 8 quality status:", quality["status"])


# 3. Define baseline screening features

SCREENING_FEATURES = [
    "age_years",
    "sex",
    "bun_mg_dl",
    "serum_albumin_g_dl",
    "bmi_kg_m2",
    "hba1c_pct",
    "glucose_mg_dl",
    "potassium_mmol_l",
    "sodium_mmol_l",
    "uric_acid_mg_dl",
    "systolic_bp_mmhg",
    "diastolic_bp_mmhg",
    "hypertension_history",
    "diabetes_history"
]


# 4. Define longitudinal prediction features

TEMPORAL_FEATURES = SCREENING_FEATURES + [
    "serum_creatinine_mg_dl",
    "urine_albumin_ug_ml",
    "urine_creatinine_mg_dl",
    EGFR,
    UACR,
    TARGET,
    "month",
    "egfr_change_from_baseline",
    "egfr_decline_pct"
]


# 5. Split synthetic patients

train, temporary = train_test_split(
    baseline[["patient_id", TARGET]],
    test_size=0.30,
    random_state=SEED,
    stratify=baseline[TARGET]
)

validation, test = train_test_split(
    temporary,
    test_size=0.50,
    random_state=SEED,
    stratify=temporary[TARGET]
)

patient_splits = {
    "train": set(train["patient_id"]),
    "validation": set(validation["patient_id"]),
    "test": set(test["patient_id"])
}


# 6. Validate patient isolation

overlap_checks = {
    "train_validation": len(
        patient_splits["train"]
        & patient_splits["validation"]
    ),

    "train_test": len(
        patient_splits["train"]
        & patient_splits["test"]
    ),

    "validation_test": len(
        patient_splits["validation"]
        & patient_splits["test"]
    )
}

assert all(
    value == 0
    for value in overlap_checks.values()
)

assert set.union(
    *patient_splits.values()
) == set(baseline["patient_id"])

print("\nPATIENT SPLITTING")

for split, ids in patient_splits.items():
    print(split, ":", len(ids))

print("\nPatient overlap:", overlap_checks)


# 7. Save patient split manifest

manifest = pd.concat([
    pd.DataFrame({
        "patient_id": sorted(ids),
        "split": split
    })
    for split, ids in patient_splits.items()
], ignore_index=True)

manifest.to_csv(
    OUTPUT / "synthetic_patient_split_manifest.csv",
    index=False
)


# 8. Dataset saving utility

dataset_inventory = []


def save_dataset(
    df, task, split, features, target,
    id_column, source
):

    folder = OUTPUT / task

    folder.mkdir(
        parents=True,
        exist_ok=True
    )

    columns = list(dict.fromkeys(
        [id_column] + features + [target]
    ))

    result = df[columns].copy()

    assert result[target].notna().all()

    assert target not in features

    assert id_column not in features

    path = folder / f"{split}.csv"

    result.to_csv(path, index=False)

    dataset_inventory.append({

        "task": task,

        "split": split,

        "source": source,

        "records": len(result),

        "unique_patients":
            result[id_column].nunique(),

        "input_features": len(features),

        "target": target,

        "missing_feature_cells":
            int(result[features].isna().sum().sum()),

        "positive_labels": (
            int(result[target].sum())
            if target in [
                TARGET,
                "next_visit_marker_abnormal",
                "marker_12_months_ahead",
                "simulated_12m_decline_20pct"
            ]
            else None
        ),

        "sha256": hashlib.sha256(
            path.read_bytes()
        ).hexdigest(),

        "file": str(path.relative_to(ROOT))
    })

    print(
        f"{task:35s} "
        f"{split:12s} "
        f"records={len(result)}"
    )


# 9. Prepare real baseline screening datasets
# Preserve the original Phase 3 splits.

print("\nREAL BASELINE DATASETS")

real_ids = {}

for split in ["train", "validation", "test"]:

    df = pd.read_csv(
        ROOT / "outputs" / "phase_03"
        / f"real_{split}.csv"
    )

    assert df["participant_id"].is_unique

    real_ids[split] = set(df["participant_id"])

    save_dataset(
        df,
        task="real_baseline_screening",
        split=split,
        features=SCREENING_FEATURES,
        target=TARGET,
        id_column="participant_id",
        source="NHANES"
    )

assert not real_ids["train"] & real_ids["validation"]
assert not real_ids["train"] & real_ids["test"]
assert not real_ids["validation"] & real_ids["test"]


# 10. Prepare synthetic baseline datasets

print("\nSYNTHETIC BASELINE DATASETS")

for split, ids in patient_splits.items():

    df = baseline[
        baseline["patient_id"].isin(ids)
    ].copy()

    save_dataset(
        df,
        task="synthetic_baseline_screening",
        split=split,
        features=SCREENING_FEATURES,
        target=TARGET,
        id_column="patient_id",
        source="Gaussian Copula"
    )


# 11. Merge longitudinal features with future labels

assert not longitudinal.duplicated(
    ["patient_id", "month"]
).any()

assert not labels.duplicated(
    ["patient_id", "month"]
).any()

merged = longitudinal.merge(
    labels,
    on=["patient_id", "month"],
    how="outer",
    validate="one_to_one",
    indicator=True
)

assert (merged["_merge"] == "both").all()

merged = merged.drop(columns="_merge")

assert len(merged) == len(longitudinal)

print("\nLongitudinal label merge:", len(merged))


# 12. Define temporal prediction tasks

TASKS = {

    "six_month_egfr_regression": {
        "target": "next_visit_egfr",
        "horizon_months": 6,
        "expected_records": 40000
    },

    "six_month_marker_classification": {
        "target": "next_visit_marker_abnormal",
        "horizon_months": 6,
        "expected_records": 40000
    },

    "twelve_month_egfr_regression": {
        "target": "egfr_12_months_ahead",
        "horizon_months": 12,
        "expected_records": 30000
    },

    "twelve_month_marker_classification": {
        "target": "marker_12_months_ahead",
        "horizon_months": 12,
        "expected_records": 30000
    },

    "twelve_month_decline_classification": {
        "target": "simulated_12m_decline_20pct",
        "horizon_months": 12,
        "expected_records": 30000
    }
}


# 13. Prevent future feature leakage

future_columns = set(labels.columns) - {
    "patient_id",
    "month"
}

assert not (
    set(TEMPORAL_FEATURES)
    & future_columns
)

assert not (
    set(SCREENING_FEATURES)
    & {
        TARGET,
        EGFR,
        UACR,
        "serum_creatinine_mg_dl",
        "urine_albumin_ug_ml",
        "urine_creatinine_mg_dl"
    }
)


# 14. Prepare longitudinal ML datasets

print("\nLONGITUDINAL PREDICTION DATASETS")

for task, config in TASKS.items():

    target = config["target"]

    horizon = config["horizon_months"]

    eligible = merged[
        merged[target].notna()
    ].copy()

    assert len(eligible) == config["expected_records"]

    assert (
        eligible["month"] + horizon <= 24
    ).all()

    for split, ids in patient_splits.items():

        df = eligible[
            eligible["patient_id"].isin(ids)
        ].copy()

        df = df.sort_values(
            ["patient_id", "month"]
        )

        assert not df.duplicated(
            ["patient_id", "month"]
        ).any()

        expected_per_patient = (
            4 if horizon == 6 else 3
        )

        assert len(df) == (
            len(ids) * expected_per_patient
        )

        assert df[TEMPORAL_FEATURES].notna().all().all()

        if "classification" in task:

            df[target] = df[target].astype(int)

            assert df[target].isin([0, 1]).all()

        save_dataset(
            df,
            task=task,
            split=split,
            features=TEMPORAL_FEATURES,
            target=target,
            id_column="patient_id",
            source="Assumption-based Monte Carlo"
        )


# 15. Create dataset inventory

inventory = pd.DataFrame(dataset_inventory)

inventory.to_csv(
    REPORTS / "09_ml_dataset_inventory.csv",
    index=False
)


# 16. Feature and target schema

schema = {

    "baseline_screening": {

        "task_type": "binary_classification",

        "features": SCREENING_FEATURES,

        "target": TARGET,

        "target_definition":
            "eGFR < 60 or UACR >= 30",

        "excluded_target_definition_inputs": [
            EGFR,
            UACR,
            "serum_creatinine_mg_dl",
            "urine_albumin_ug_ml",
            "urine_creatinine_mg_dl"
        ],

        "interpretation":
            "Abnormal kidney marker screening, "
            "not confirmed CKD diagnosis"
    },

    "longitudinal_prediction": {

        "features": TEMPORAL_FEATURES,

        "tasks": TASKS,

        "interpretation":
            "Prediction of simulated future outcomes, "
            "not clinically validated progression"
    },

    "categorical_features": [
        "sex",
        "hypertension_history",
        "diabetes_history"
    ],

    "identifier_columns": [
        "patient_id",
        "participant_id"
    ],

    "preprocessing_policy": {

        "imputation":
            "Fit only on training data",

        "scaling":
            "Fit only on training data",

        "categorical_encoding":
            "Fit only on training data",

        "identifiers":
            "Exclude from model inputs",

        "class_balancing":
            "Training split only",

        "test_set":
            "Final evaluation only"
    }
}

with open(
    OUTPUT / "ml_feature_target_schema.json",
    "w"
) as file:

    json.dump(schema, file, indent=4)


# 17. Final preparation report

report = {

    "synthetic_patients": len(baseline),

    "longitudinal_records": len(longitudinal),

    "synthetic_patient_splits": {
        split: len(ids)
        for split, ids in patient_splits.items()
    },

    "patient_overlap_checks": overlap_checks,

    "baseline_screening_features":
        len(SCREENING_FEATURES),

    "temporal_prediction_features":
        len(TEMPORAL_FEATURES),

    "total_ml_tasks": int(
        inventory["task"].nunique()
    ),

    "total_dataset_files": len(inventory),

    "real_split_preserved": True,

    "synthetic_patient_isolation": True,

    "direct_baseline_target_leakage_check": True,

    "future_feature_leakage_check": True,

    "imputation_performed": False,

    "scaling_performed": False,

    "model_training_performed": False,

    "clinical_validation_completed": False,

    "real_longitudinal_test_available": False,

    "ml_utility_evaluation_completed": False,

    "random_seed": SEED,

    "status": "ML_DATASETS_PREPARED"
}

with open(
    REPORTS / "09_ml_preparation_report.json",
    "w"
) as file:

    json.dump(report, file, indent=4)


# 18. Final output

print("\n" + "=" * 60)
print("PHASE 9 - FINAL RESULTS")
print("=" * 60)

print(json.dumps(report, indent=4))

print("\nDATASET INVENTORY")

print(
    inventory[
        [
            "task",
            "split",
            "records",
            "input_features",
            "positive_labels"
        ]
    ].to_string(index=False)
)

print("\nPHASE 9 - ML PREPARATION COMPLETED")

print("Datasets saved in:", OUTPUT)
print("Reports saved in:", REPORTS)