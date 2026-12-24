from pathlib import Path
import pandas as pd
import numpy as np
import json

# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

DATA = ROOT / "data" / "extracted" / "nhanes"
OUTPUT = ROOT / "outputs" / "phase_02"
REPORTS = ROOT / "reports"

OUTPUT.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)

print("=" * 60)
print("PHASE 2B - NHANES INTEGRATION AND CLEANING")
print("=" * 60)

# 2. Load datasets

datasets = {}

for file in sorted(DATA.iterdir()):

    if file.suffix.lower() != ".xpt":
        continue

    name = file.stem.upper()

    datasets[name] = pd.read_sas(
        file,
        format="xport",
        encoding="infer"
    )

    print(
        f"{name}: {datasets[name].shape}"
    )

# 3. Validate participant identifiers

for name, frame in datasets.items():

    assert "SEQN" in frame.columns, (
        f"SEQN missing in {name}"
    )

    assert frame["SEQN"].notna().all(), (
        f"Missing participant IDs in {name}"
    )

    assert frame["SEQN"].is_unique, (
        f"Duplicate participant IDs in {name}"
    )

# 4. Merge datasets

df = datasets["P_DEMO"].copy()

for name, frame in datasets.items():

    if name == "P_DEMO":
        continue

    # Avoid overlapping non-ID columns

    columns = [
        col for col in frame.columns
        if col == "SEQN" or col not in df.columns
    ]

    df = df.merge(
        frame[columns],
        on="SEQN",
        how="left",
        validate="one_to_one"
    )

    print(f"Merged {name}: {df.shape}")

total_participants = len(df)

print("\nTotal merged participants:",
      total_participants)

# 5. Select adult population

df = df[df["RIDAGEYR"] >= 18].copy()

adult_count = len(df)

print("Adult participants:", adult_count)

# 6. Calculate average blood pressure

systolic_columns = [
    "BPXOSY1", "BPXOSY2", "BPXOSY3"
]

diastolic_columns = [
    "BPXODI1", "BPXODI2", "BPXODI3"
]

df["systolic_bp"] = df[
    systolic_columns
].mean(axis=1)

df["diastolic_bp"] = df[
    diastolic_columns
].mean(axis=1)

# 7. Feature mapping

feature_mapping = {
    "SEQN": "participant_id",
    "RIDAGEYR": "age_years",
    "RIAGENDR": "sex",
    "LBXSCR": "serum_creatinine_mg_dl",
    "LBXSBU": "bun_mg_dl",
    "LBXSAL": "serum_albumin_g_dl",
    "URXUMA": "urine_albumin_ug_ml",
    "URXUCR": "urine_creatinine_mg_dl",
    "URDACT": "uacr_mg_g",
    "BMXBMI": "bmi_kg_m2",
    "LBXGH": "hba1c_pct",
    "LBXSGL": "glucose_mg_dl",
    "LBXSKSI": "potassium_mmol_l",
    "LBXSNASI": "sodium_mmol_l",
    "LBXSUA": "uric_acid_mg_dl",
    "BPQ020": "hypertension_history",
    "DIQ010": "diabetes_history",
    "RIDEXPRG": "pregnancy_status",
    "systolic_bp": "systolic_bp_mmhg",
    "diastolic_bp": "diastolic_bp_mmhg"
}

# Verify required columns

missing_columns = [
    col for col in feature_mapping
    if col not in df.columns
]

if missing_columns:
    raise ValueError(
        f"Missing required columns: {missing_columns}"
    )

clean = df[
    list(feature_mapping.keys())
].rename(columns=feature_mapping).copy()

# 8. Standardize participant IDs

clean["participant_id"] = (
    clean["participant_id"].astype(int)
)

# 9. Standardize categorical values

clean["sex"] = clean["sex"].map({
    1: "male",
    2: "female"
})

clean["hypertension_history"] = (
    clean["hypertension_history"].map({
        1: 1,
        2: 0
    })
)

clean["diabetes_history"] = (
    clean["diabetes_history"].map({
        1: 1,
        2: 0
    })
)

# Other questionnaire responses remain missing.

# 10. Basic numerical validation

positive_columns = [
    "serum_creatinine_mg_dl",
    "bun_mg_dl",
    "serum_albumin_g_dl",
    "urine_creatinine_mg_dl",
    "bmi_kg_m2",
    "hba1c_pct",
    "glucose_mg_dl",
    "potassium_mmol_l",
    "sodium_mmol_l",
    "uric_acid_mg_dl",
    "systolic_bp_mmhg",
    "diastolic_bp_mmhg"
]

invalid_counts = {}

for column in positive_columns:

    invalid = (
        clean[column].notna()
        & (clean[column] <= 0)
    )

    invalid_counts[column] = int(
        invalid.sum()
    )

    clean.loc[invalid, column] = np.nan

# Non-negative measurements

for column in [
    "uacr_mg_g",
    "urine_albumin_ug_ml"
]:

    invalid = clean[column] < 0

    invalid_counts[column] = int(
        invalid.sum()
    )

    clean.loc[invalid, column] = np.nan

# 11. Blood pressure consistency

invalid_bp = (
    clean["systolic_bp_mmhg"].notna()
    & clean["diastolic_bp_mmhg"].notna()
    & (
        clean["systolic_bp_mmhg"]
        <= clean["diastolic_bp_mmhg"]
    )
)

invalid_counts["bp_consistency"] = int(
    invalid_bp.sum()
)

clean.loc[
    invalid_bp,
    [
        "systolic_bp_mmhg",
        "diastolic_bp_mmhg"
    ]
] = np.nan

# 12. Calculate eGFR
# 2021 CKD-EPI creatinine equation

scr = clean["serum_creatinine_mg_dl"]
age = clean["age_years"]

female = clean["sex"] == "female"

kappa = np.where(
    female, 0.7, 0.9
)

alpha = np.where(
    female, -0.241, -0.302
)

sex_factor = np.where(
    female, 1.012, 1.0
)

ratio = scr / kappa

clean["egfr_ml_min_1_73m2"] = (
    142
    * np.minimum(ratio, 1) ** alpha
    * np.maximum(ratio, 1) ** (-1.200)
    * 0.9938 ** age
    * sex_factor
)

# Exclude known pregnant participants
# and records with unavailable sex.

clean.loc[
    (clean["pregnancy_status"] == 1)
    | clean["sex"].isna(),
    "egfr_ml_min_1_73m2"
] = np.nan

# 13. Kidney screening marker flag

paired = (
    clean["egfr_ml_min_1_73m2"].notna()
    & clean["uacr_mg_g"].notna()
)

abnormal = (
    (clean["egfr_ml_min_1_73m2"] < 60)
    | (clean["uacr_mg_g"] >= 30)
)

clean["kidney_marker_abnormal"] = pd.Series(
    pd.NA,
    index=clean.index,
    dtype="Int64"
)

clean.loc[
    paired,
    "kidney_marker_abnormal"
] = abnormal[paired].astype(int)

# 14. Add source information

clean["data_source"] = "NHANES"

# 15. Create kidney marker cohort

kidney_cohort = clean[
    paired
].copy()

# 16. Save datasets

clean.to_csv(
    OUTPUT / "nhanes_adult_cleaned.csv",
    index=False
)

kidney_cohort.to_csv(
    OUTPUT / "nhanes_kidney_cohort.csv",
    index=False
)

# 17. Missing values report

missing_report = pd.DataFrame({
    "feature": clean.columns,
    "missing_count": clean.isna().sum().values,
    "missing_percentage": (
        clean.isna().mean() * 100
    ).round(2).values
})

missing_report.to_csv(
    REPORTS / "02_nhanes_missingness.csv",
    index=False
)

# 18. Feature mapping report

pd.DataFrame({
    "original_feature": feature_mapping.keys(),
    "standardized_feature": feature_mapping.values()
}).to_csv(
    REPORTS / "02_nhanes_feature_mapping.csv",
    index=False
)

# 19. Generate quality report

report = {
    "datasets_processed": len(datasets),
    "merged_participants": total_participants,
    "adult_participants": adult_count,
    "excluded_non_adults": (
        total_participants - adult_count
    ),
    "cleaned_columns": len(clean.columns),
    "duplicate_ids": int(
        clean["participant_id"].duplicated().sum()
    ),
    "paired_kidney_marker_records": len(
        kidney_cohort
    ),
    "abnormal_marker_records": int(
        (kidney_cohort["kidney_marker_abnormal"] == 1).sum()
    ),
    "normal_marker_records": int(
        (kidney_cohort["kidney_marker_abnormal"] == 0).sum()
    ),
    "invalid_values_detected": invalid_counts
}

with open(
    REPORTS / "02_nhanes_quality_report.json",
    "w"
) as file:

    json.dump(report, file, indent=4)

# 20. Final output

print("\n" + "=" * 60)
print("PHASE 2B - FINAL RESULTS")
print("=" * 60)

print(json.dumps(report, indent=4))

print("\nCleaned dataset shape:", clean.shape)

print("Kidney cohort shape:",
      kidney_cohort.shape)

print("\nPHASE 2B - CLEANING COMPLETED")
print("Dataset saved in:", OUTPUT)
print("Reports saved in:", REPORTS)