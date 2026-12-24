from pathlib import Path
import pandas as pd
import numpy as np
import json

from sklearn.model_selection import train_test_split

# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

INPUT = (
    ROOT / "outputs" / "phase_02"
    / "nhanes_kidney_cohort.csv"
)

OUTPUT = ROOT / "outputs" / "phase_03"
REPORTS = ROOT / "reports"

OUTPUT.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)

SEED = 42
TARGET = "kidney_marker_abnormal"

print("=" * 60)
print("PHASE 3 - DATA VALIDATION AND SPLITTING")
print("=" * 60)

# 2. Load cleaned dataset

df = pd.read_csv(INPUT)

print("\nDataset shape:", df.shape)

# 3. Data validation

checks = {
    "unique_participant_ids":
        bool(df["participant_id"].is_unique),

    "no_missing_participant_ids":
        bool(df["participant_id"].notna().all()),

    "adult_population":
        bool((df["age_years"] >= 18).all()),

    "valid_sex":
        bool(df["sex"].isin(
            ["male", "female"]
        ).all()),

    "positive_creatinine":
        bool((
            df["serum_creatinine_mg_dl"] > 0
        ).all()),

    "non_negative_uacr":
        bool((df["uacr_mg_g"] >= 0).all()),

    "positive_egfr":
        bool((
            df["egfr_ml_min_1_73m2"] > 0
        ).all()),

    "valid_target":
        bool(df[TARGET].isin([0, 1]).all()),

    "no_missing_target":
        bool(df[TARGET].notna().all())
}

# 4. Blood pressure validation

bp = df.dropna(subset=[
    "systolic_bp_mmhg",
    "diastolic_bp_mmhg"
])

checks["valid_blood_pressure"] = bool(
    (
        bp["systolic_bp_mmhg"]
        > bp["diastolic_bp_mmhg"]
    ).all()
)

# 5. Check finite kidney marker values

marker_columns = [
    "serum_creatinine_mg_dl",
    "uacr_mg_g",
    "egfr_ml_min_1_73m2"
]

checks["finite_kidney_markers"] = bool(
    np.isfinite(
        df[marker_columns].to_numpy()
    ).all()
)

# 6. Validate target consistency

expected_target = (
    (df["egfr_ml_min_1_73m2"] < 60)
    | (df["uacr_mg_g"] >= 30)
).astype(int)

checks["target_consistency"] = bool(
    (expected_target == df[TARGET]).all()
)

# 7. Display validation results

print("\nDATA VALIDATION RESULTS")

for name, passed in checks.items():

    status = "PASS" if passed else "FAIL"

    print(f"{name}: {status}")

failed_checks = [
    name for name, passed in checks.items()
    if not passed
]

if failed_checks:

    raise ValueError(
        f"Validation failed: {failed_checks}"
    )

print("\nAll implemented validation checks passed.")

# 8. First split: 70% training, 30% temporary

train, temp = train_test_split(
    df,
    test_size=0.30,
    random_state=SEED,
    stratify=df[TARGET]
)

# 9. Second split: validation and testing

validation, test = train_test_split(
    temp,
    test_size=0.50,
    random_state=SEED,
    stratify=temp[TARGET]
)

# 10. Data leakage checks

train_ids = set(train["participant_id"])

validation_ids = set(
    validation["participant_id"]
)

test_ids = set(test["participant_id"])

overlap_checks = {
    "train_validation_overlap":
        len(train_ids & validation_ids),

    "train_test_overlap":
        len(train_ids & test_ids),

    "validation_test_overlap":
        len(validation_ids & test_ids)
}

assert all(
    value == 0
    for value in overlap_checks.values()
), "Participant overlap detected"

assert (
    len(train)
    + len(validation)
    + len(test)
    == len(df)
), "Record count mismatch"

assert (
    train_ids | validation_ids | test_ids
    == set(df["participant_id"])
), "Participant coverage mismatch"

# 11. Save split datasets

train.to_csv(
    OUTPUT / "real_train.csv",
    index=False
)

validation.to_csv(
    OUTPUT / "real_validation.csv",
    index=False
)

test.to_csv(
    OUTPUT / "real_test.csv",
    index=False
)

# 12. Generate split summary

summary = []

for name, dataset in [
    ("train", train),
    ("validation", validation),
    ("test", test)
]:

    abnormal = int(
        (dataset[TARGET] == 1).sum()
    )

    normal = int(
        (dataset[TARGET] == 0).sum()
    )

    summary.append({
        "dataset": name,
        "records": len(dataset),
        "normal_marker_records": normal,
        "abnormal_marker_records": abnormal,
        "abnormal_percentage": round(
            abnormal / len(dataset) * 100,
            2
        )
    })

summary_df = pd.DataFrame(summary)

summary_df.to_csv(
    REPORTS / "03_split_summary.csv",
    index=False
)

# 13. Save participant split manifest

manifest = pd.concat([
    train[["participant_id"]].assign(
        split="train"
    ),
    validation[["participant_id"]].assign(
        split="validation"
    ),
    test[["participant_id"]].assign(
        split="test"
    )
], ignore_index=True)

manifest.to_csv(
    REPORTS / "03_split_manifest.csv",
    index=False
)

# 14. Save validation report

report = {
    "total_records": len(df),
    "training_records": len(train),
    "validation_records": len(validation),
    "testing_records": len(test),
    "random_seed": SEED,
    "split_method": "stratified",
    "validation_checks": checks,
    "overlap_checks": overlap_checks,
    "split_summary": summary,
    "status": "passed"
}

with open(
    REPORTS / "03_validation_report.json",
    "w"
) as file:

    json.dump(report, file, indent=4)

# 15. Display final results

print("\n" + "=" * 60)
print("DATA SPLITTING RESULTS")
print("=" * 60)

print(summary_df.to_string(index=False))

print("\nDATA LEAKAGE CHECKS")

for name, value in overlap_checks.items():

    print(f"{name}: {value}")

print("\nTotal records preserved:", len(df))

print("\nPHASE 3 - COMPLETED")

print("Datasets saved in:", OUTPUT)
print("Reports saved in:", REPORTS)