from pathlib import Path
import pandas as pd
import numpy as np
import json
import hashlib

# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

OUTPUT = ROOT / "outputs" / "phase_09b"
REPORTS = ROOT / "reports"

OUTPUT.mkdir(parents=True, exist_ok=True)

EGFR = "egfr_ml_min_1_73m2"

print("=" * 60)
print("PHASE 9B - TARGET REFINEMENT")
print("=" * 60)


# 2. Load existing datasets

longitudinal = pd.read_csv(
    ROOT / "outputs" / "phase_07"
    / "synthetic_longitudinal.csv"
)

labels = pd.read_csv(
    ROOT / "outputs" / "phase_07"
    / "future_outcome_labels.csv"
)

manifest = pd.read_csv(
    ROOT / "outputs" / "phase_09"
    / "synthetic_patient_split_manifest.csv"
)

with open(
    ROOT / "outputs" / "phase_09"
    / "ml_feature_target_schema.json"
) as file:

    schema = json.load(file)

FEATURES = schema[
    "longitudinal_prediction"
]["features"]

assert manifest["patient_id"].is_unique

assert not longitudinal.duplicated(
    ["patient_id", "month"]
).any()

assert not labels.duplicated(
    ["patient_id", "month"]
).any()


# 3. Merge measurements and future labels

merged = longitudinal.merge(
    labels,
    on=["patient_id", "month"],
    how="outer",
    validate="one_to_one",
    indicator=True
)

assert (merged["_merge"] == "both").all()

merged = merged.drop(columns="_merge")

merged = merged.merge(
    manifest,
    on="patient_id",
    how="left",
    validate="many_to_one"
)

assert merged["split"].notna().all()

assert len(merged) == 50000

assert (
    merged.groupby("patient_id")["split"]
    .nunique() == 1
).all()

print("\nLongitudinal records:", len(merged))
print("Input features:", len(FEATURES))


# 4. Select eligible 12-month observations

eligible = merged[
    merged["egfr_12_months_ahead"].notna()
].copy()

assert len(eligible) == 30000

assert (eligible[EGFR] > 0).all()

assert (eligible["month"] + 12 <= 24).all()


# 5. Calculate future eGFR changes

eligible["future_egfr_change_12m"] = (
    eligible["egfr_12_months_ahead"]
    - eligible[EGFR]
)

eligible["future_egfr_decline_pct_12m"] = (
    (
        eligible[EGFR]
        - eligible["egfr_12_months_ahead"]
    )
    / eligible[EGFR]
    * 100
)


# 6. Generate alternative targets

THRESHOLDS = [5, 10, 15, 20]

for threshold in THRESHOLDS:

    target = f"simulated_decline_{threshold}pct_12m"

    eligible[target] = (
        eligible["egfr_12_months_ahead"]
        <= eligible[EGFR] * (1 - threshold / 100)
    ).astype(int)


# Verify original target is preserved

assert (
    eligible["simulated_decline_20pct_12m"]
    == eligible["simulated_12m_decline_20pct"]
).all()


# 7. Prepare 24-month outcome dataset

first = merged[
    merged["month"] == 0
].copy()

last = merged[
    merged["month"] == 24
][["patient_id", EGFR]].copy()

last = last.rename(columns={
    EGFR: "future_egfr_24m"
})

two_year = first.merge(
    last,
    on="patient_id",
    validate="one_to_one"
)

assert len(two_year) == 10000

two_year["simulated_decline_20pct_24m"] = (
    two_year["future_egfr_24m"]
    <= two_year[EGFR] * 0.80
).astype(int)


# 8. Define candidate classification tasks

CANDIDATES = {}

for threshold in THRESHOLDS:

    target = f"simulated_decline_{threshold}pct_12m"

    CANDIDATES[target] = eligible

CANDIDATES[
    "simulated_decline_20pct_24m"
] = two_year


# 9. Class balance analysis

balance_results = []

for target, dataset in CANDIDATES.items():

    for split in ["train", "validation", "test"]:

        df = dataset[
            dataset["split"] == split
        ]

        positives = int(df[target].sum())

        negatives = len(df) - positives

        positive_patients = df.loc[
            df[target] == 1,
            "patient_id"
        ].nunique()

        negative_patients = df.loc[
            df[target] == 0,
            "patient_id"
        ].nunique()

        balance_results.append({

            "target": target,

            "split": split,

            "records": len(df),

            "positive_labels": positives,

            "negative_labels": negatives,

            "positive_patients": positive_patients,

            "negative_patients": negative_patients,

            "positive_percentage": round(
                positives / len(df) * 100,
                4
            )
        })

balance = pd.DataFrame(balance_results)

balance.to_csv(
    REPORTS / "09b_class_balance_analysis.csv",
    index=False
)

print("\nCLASS BALANCE ANALYSIS")

print(balance.to_string(index=False))


# 10. Preliminary readiness criteria
# Engineering heuristics, not clinical standards.

MIN_TRAIN_PATIENTS = 100
MIN_EVAL_PATIENTS = 30

readiness = []

for target in CANDIDATES:

    rows = balance[
        balance["target"] == target
    ].set_index("split")

    train_ok = min(
        rows.loc["train", "positive_patients"],
        rows.loc["train", "negative_patients"]
    ) >= MIN_TRAIN_PATIENTS

    validation_ok = min(
        rows.loc["validation", "positive_patients"],
        rows.loc["validation", "negative_patients"]
    ) >= MIN_EVAL_PATIENTS

    test_ok = min(
        rows.loc["test", "positive_patients"],
        rows.loc["test", "negative_patients"]
    ) >= MIN_EVAL_PATIENTS

    ready = bool(
        train_ok and validation_ok and test_ok
    )

    readiness.append({

        "target": target,

        "training_check": bool(train_ok),

        "validation_check": bool(validation_ok),

        "testing_check": bool(test_ok),

        "status": (
            "POC_EXPERIMENT_CANDIDATE"
            if ready
            else "INSUFFICIENT_CLASS_SUPPORT"
        )
    })

readiness_df = pd.DataFrame(readiness)

readiness_df.to_csv(
    REPORTS / "09b_dataset_readiness.csv",
    index=False
)

print("\nDATASET READINESS")

print(readiness_df.to_string(index=False))


# 11. Export datasets without future leakage

inventory = []


def export_task(dataset, target):

    assert target not in FEATURES

    assert not any(
        column.startswith("future_")
        or column.startswith("simulated_decline_")
        for column in FEATURES
    )

    folder = OUTPUT / target

    folder.mkdir(parents=True, exist_ok=True)

    for split in ["train", "validation", "test"]:

        df = dataset[
            dataset["split"] == split
        ].copy()

        result = df[
            ["patient_id"] + FEATURES + [target]
        ].copy()

        assert result.notna().all().all()

        assert not result.duplicated(
            ["patient_id", "month"]
        ).any()

        assert np.isfinite(
            result.select_dtypes(
                include=[np.number]
            ).to_numpy()
        ).all()

        path = folder / f"{split}.csv"

        result.to_csv(path, index=False)

        inventory.append({

            "task": target,

            "split": split,

            "records": len(result),

            "file": str(path.relative_to(ROOT)),

            "sha256": hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
        })


# Export candidates for documented experiments

for target, dataset in CANDIDATES.items():

    export_task(dataset, target)


# Export continuous eGFR change regression

export_task(
    eligible,
    "future_egfr_change_12m"
)

pd.DataFrame(inventory).to_csv(
    REPORTS / "09b_dataset_inventory.csv",
    index=False
)


# 12. Final report

report = {

    "longitudinal_records": len(longitudinal),

    "eligible_12_month_records": len(eligible),

    "eligible_24_month_records": len(two_year),

    "alternative_classification_targets": 5,

    "additional_regression_targets": 1,

    "dataset_files": len(inventory),

    "original_target_preserved": True,

    "original_patient_splits_preserved": True,

    "oversampling_performed": False,

    "simulation_parameters_modified": False,

    "future_feature_leakage_check": True,

    "minimum_training_patients_per_class":
        MIN_TRAIN_PATIENTS,

    "minimum_evaluation_patients_per_class":
        MIN_EVAL_PATIENTS,

    "classification_readiness": readiness,

    "clinical_validation_completed": False,

    "model_training_performed": False,

    "status": "TARGET_REFINEMENT_COMPLETED"
}

with open(
    REPORTS / "09b_target_refinement_report.json",
    "w"
) as file:

    json.dump(report, file, indent=4)

print("\n" + "=" * 60)
print("PHASE 9B - FINAL RESULTS")
print("=" * 60)

print(json.dumps(report, indent=4))

print("\nPHASE 9B - TARGET REFINEMENT COMPLETED")

print("Datasets saved in:", OUTPUT)
print("Reports saved in:", REPORTS)