from pathlib import Path
import pandas as pd
import numpy as np
import json
import hashlib

from scipy.stats import norm


# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

MODEL = (
    ROOT / "outputs" / "phase_05"
    / "models" / "gaussian_copula_model.npz"
)

OUTPUT = ROOT / "outputs" / "phase_06"
REPORTS = ROOT / "reports"

OUTPUT.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)

N_PATIENTS = 10000
SEED = 42
BATCH_SIZE = 2000
MAX_BATCHES = 100

rng = np.random.default_rng(SEED)

print("=" * 60)
print("PHASE 6 - SYNTHETIC DATA GENERATION")
print("=" * 60)


# 2. Load fitted Gaussian Copula model

with np.load(MODEL, allow_pickle=False) as model:

    correlation = model["correlation"]

    FEATURES = model["feature_names"].tolist()

    CATEGORICAL_FEATURES = (
        model["categorical_features"].tolist()
    )

    marginals = {
        feature: model[
            f"marginal_{feature}"
        ].copy()
        for feature in FEATURES
    }

print("\nStatistical model loaded.")

print("Model features:", len(FEATURES))

print(
    "Correlation matrix shape:",
    correlation.shape
)


# 3. Validate loaded model

assert correlation.shape == (
    len(FEATURES),
    len(FEATURES)
)

assert np.isfinite(correlation).all()

assert np.allclose(
    correlation,
    correlation.T
)

assert np.allclose(
    np.diag(correlation),
    1.0
)

np.linalg.cholesky(correlation)

for feature, values in marginals.items():

    assert len(values) > 0
    assert np.isfinite(values).all()

    assert np.all(
        np.diff(values) >= 0
    )

    if feature in CATEGORICAL_FEATURES:

        assert np.isin(
            values, [0, 1]
        ).all()

print("Loaded model validation: PASS")


# 4. Synthetic sampling function

def generate_batch(n):

    # Sample correlated Gaussian values.

    gaussian_samples = rng.multivariate_normal(
        mean=np.zeros(len(FEATURES)),
        cov=correlation,
        size=n,
        check_valid="raise"
    )

    # Convert Gaussian values to probabilities.

    uniform_samples = norm.cdf(
        gaussian_samples
    )

    uniform_samples = np.clip(
        uniform_samples,
        1e-10,
        1 - 1e-10
    )

    generated = {}

    for index, feature in enumerate(FEATURES):

        values = marginals[feature]

        probabilities = uniform_samples[
            :, index
        ]

        # Categorical empirical inverse CDF.

        if feature in CATEGORICAL_FEATURES:

            probability_zero = np.mean(
                values == 0
            )

            generated[feature] = (
                probabilities >= probability_zero
            ).astype(int)

        # Numerical empirical quantiles.

        else:

            generated[feature] = np.quantile(
                values,
                probabilities,
                method="linear"
            )

    return pd.DataFrame(generated)


# 5. Standardize generated precision

def standardize_precision(df):

    df["age_years"] = (
        df["age_years"].round().astype(int)
    )

    precision = {
        "serum_creatinine_mg_dl": 2,
        "bun_mg_dl": 1,
        "serum_albumin_g_dl": 2,
        "urine_albumin_ug_ml": 2,
        "urine_creatinine_mg_dl": 1,
        "bmi_kg_m2": 1,
        "hba1c_pct": 1,
        "glucose_mg_dl": 1,
        "potassium_mmol_l": 2,
        "sodium_mmol_l": 1,
        "uric_acid_mg_dl": 2,
        "systolic_bp_mmhg": 2,
        "diastolic_bp_mmhg": 2
    }

    for feature, decimals in precision.items():

        df[feature] = df[feature].round(
            decimals
        )

    return df


# 6. Validate generated measurements

def valid_measurements(df):

    valid = pd.Series(
        True,
        index=df.index
    )

    # Age range based on observed adult data.

    valid &= df["age_years"].between(
        18, 80
    )

    # Binary categorical values.

    for feature in CATEGORICAL_FEATURES:

        valid &= df[feature].isin([0, 1])

    # Positive numerical measurements.

    positive_features = [
        feature for feature in FEATURES
        if feature not in (
            CATEGORICAL_FEATURES
            + [
                "age_years",
                "urine_albumin_ug_ml"
            ]
        )
    ]

    for feature in positive_features:

        valid &= df[feature] > 0

    valid &= (
        df["urine_albumin_ug_ml"] >= 0
    )

    # Blood pressure consistency.

    valid &= (
        df["systolic_bp_mmhg"]
        > df["diastolic_bp_mmhg"]
    )

    # No NaN or infinite values.

    finite = np.isfinite(
        df[FEATURES].to_numpy(dtype=float)
    ).all(axis=1)

    valid &= finite

    return valid


# 7. Generate synthetic patient records

accepted_batches = []

total_generated = 0
total_rejected = 0
total_accepted = 0
batch_number = 0

print("\nGenerating synthetic patients...\n")

while (
    total_accepted < N_PATIENTS
    and batch_number < MAX_BATCHES
):

    batch_number += 1

    batch = generate_batch(BATCH_SIZE)

    batch = standardize_precision(batch)

    valid_mask = valid_measurements(batch)

    accepted = batch.loc[
        valid_mask
    ].copy()

    rejected_count = int(
        (~valid_mask).sum()
    )

    accepted_batches.append(accepted)

    total_generated += len(batch)

    total_rejected += rejected_count

    total_accepted += len(accepted)

    print(
        f"Batch {batch_number}: "
        f"generated={len(batch)}, "
        f"accepted={len(accepted)}, "
        f"rejected={rejected_count}, "
        f"total_accepted={total_accepted}"
    )

if total_accepted < N_PATIENTS:

    raise RuntimeError(
        "Unable to generate sufficient "
        "valid synthetic records."
    )


# 8. Combine accepted batches

synthetic = pd.concat(
    accepted_batches,
    ignore_index=True
)

synthetic = synthetic.iloc[
    :N_PATIENTS
].copy()

print(
    "\nFinal synthetic records:",
    len(synthetic)
)


# 9. Decode categorical features

synthetic["sex"] = synthetic["sex"].map({
    0: "female",
    1: "male"
})

synthetic["hypertension_history"] = (
    synthetic["hypertension_history"]
    .astype(int)
)

synthetic["diabetes_history"] = (
    synthetic["diabetes_history"]
    .astype(int)
)


# 10. Calculate eGFR
# CKD-EPI 2021 creatinine equation

scr = synthetic[
    "serum_creatinine_mg_dl"
]

age = synthetic["age_years"]

female = synthetic["sex"] == "female"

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

synthetic["egfr_ml_min_1_73m2"] = (
    142
    * np.minimum(ratio, 1) ** alpha
    * np.maximum(ratio, 1) ** (-1.200)
    * 0.9938 ** age
    * sex_factor
)


# 11. Calculate UACR
# Urine albumin: ug/mL
# Urine creatinine: mg/dL
# Result: mg/g

synthetic["uacr_mg_g"] = (
    synthetic["urine_albumin_ug_ml"]
    / synthetic["urine_creatinine_mg_dl"]
) * 100


# 12. Round derived measurements

synthetic["egfr_ml_min_1_73m2"] = (
    synthetic["egfr_ml_min_1_73m2"]
    .round(4)
)

synthetic["uacr_mg_g"] = (
    synthetic["uacr_mg_g"].round(4)
)


# 13. Calculate kidney screening marker

synthetic["kidney_marker_abnormal"] = (
    (
        synthetic["egfr_ml_min_1_73m2"]
        < 60
    )
    |
    (
        synthetic["uacr_mg_g"]
        >= 30
    )
).astype(int)


# 14. Generate synthetic identifiers

synthetic.insert(
    0,
    "patient_id",
    [
        f"SYN_{i:06d}"
        for i in range(
            1, len(synthetic) + 1
        )
    ]
)

synthetic["data_source"] = (
    "SYNTHETIC_GAUSSIAN_COPULA"
)

synthetic["is_synthetic"] = 1


# 15. Final validation

numeric_data = synthetic.select_dtypes(
    include=[np.number]
)

expected_target = (
    (
        synthetic["egfr_ml_min_1_73m2"]
        < 60
    )
    |
    (
        synthetic["uacr_mg_g"]
        >= 30
    )
).astype(int)

profile_duplicates = int(
    synthetic.duplicated(
        subset=FEATURES
    ).sum()
)

checks = {

    "expected_record_count": bool(
        len(synthetic) == N_PATIENTS
    ),

    "unique_patient_ids": bool(
        synthetic["patient_id"].is_unique
    ),

    "synthetic_id_format": bool(
        synthetic["patient_id"]
        .str.startswith("SYN_").all()
    ),

    "no_missing_values": bool(
        synthetic.notna().all().all()
    ),

    "finite_numeric_values": bool(
        np.isfinite(
            numeric_data.to_numpy()
        ).all()
    ),

    "valid_age": bool(
        synthetic["age_years"]
        .between(18, 80).all()
    ),

    "valid_sex": bool(
        synthetic["sex"].isin(
            ["male", "female"]
        ).all()
    ),

    "valid_hypertension": bool(
        synthetic["hypertension_history"]
        .isin([0, 1]).all()
    ),

    "valid_diabetes": bool(
        synthetic["diabetes_history"]
        .isin([0, 1]).all()
    ),

    "positive_creatinine": bool(
        (
            synthetic[
                "serum_creatinine_mg_dl"
            ] > 0
        ).all()
    ),

    "positive_egfr": bool(
        (
            synthetic[
                "egfr_ml_min_1_73m2"
            ] > 0
        ).all()
    ),

    "non_negative_uacr": bool(
        (
            synthetic["uacr_mg_g"] >= 0
        ).all()
    ),

    "blood_pressure_consistency": bool(
        (
            synthetic["systolic_bp_mmhg"]
            > synthetic["diastolic_bp_mmhg"]
        ).all()
    ),

    "target_consistency": bool(
        (
            expected_target
            == synthetic[
                "kidney_marker_abnormal"
            ]
        ).all()
    ),

    "no_duplicate_profiles": bool(
        profile_duplicates == 0
    ),

    "synthetic_source_tracking": bool(
        (
            synthetic["is_synthetic"] == 1
        ).all()
    )
}

print("\nFINAL DATA VALIDATION")

for name, passed in checks.items():

    print(
        f"{name}: "
        f"{'PASS' if passed else 'FAIL'}"
    )

if not all(checks.values()):

    failed = [
        name for name, passed in checks.items()
        if not passed
    ]

    raise ValueError(
        f"Synthetic validation failed: {failed}"
    )


# 16. Save synthetic dataset

DATASET_FILE = (
    OUTPUT / "synthetic_baseline.csv"
)

synthetic.to_csv(
    DATASET_FILE,
    index=False
)


# 17. Save descriptive statistics

statistics = numeric_data.describe(
    percentiles=[
        0.01, 0.05, 0.25,
        0.50, 0.75, 0.95, 0.99
    ]
).T

statistics["skewness"] = (
    numeric_data.skew()
)

statistics.to_csv(
    REPORTS / "06_synthetic_statistics.csv"
)


# 18. Save feature data dictionary

derived_features = {
    "egfr_ml_min_1_73m2":
        "CKD-EPI 2021 creatinine equation",

    "uacr_mg_g":
        "Urine albumin to creatinine ratio",

    "kidney_marker_abnormal":
        "eGFR < 60 or UACR >= 30"
}

dictionary = []

for feature in synthetic.columns:

    if feature in derived_features:

        method = derived_features[feature]

    elif feature in CATEGORICAL_FEATURES:

        method = (
            "Copula empirical categorical sampling"
        )

    elif feature in FEATURES:

        method = (
            "Copula empirical quantile sampling"
        )

    else:

        method = "Generated metadata"

    dictionary.append({
        "feature": feature,
        "data_type": str(
            synthetic[feature].dtype
        ),
        "generation_method": method
    })

pd.DataFrame(dictionary).to_csv(
    REPORTS / "06_synthetic_data_dictionary.csv",
    index=False
)


# 19. Class distribution

abnormal_count = int(
    (
        synthetic["kidney_marker_abnormal"]
        == 1
    ).sum()
)

normal_count = int(
    (
        synthetic["kidney_marker_abnormal"]
        == 0
    ).sum()
)

abnormal_rate = round(
    abnormal_count / len(synthetic) * 100,
    2
)


# 20. Generation report

report = {

    "generator": "Gaussian Copula",

    "random_seed": SEED,

    "requested_records": N_PATIENTS,

    "total_candidates_generated":
        total_generated,

    "rejected_candidates":
        total_rejected,

    "accepted_candidates":
        total_accepted,

    "unused_accepted_candidates":
        total_accepted - len(synthetic),

    "acceptance_percentage": round(
        total_accepted
        / total_generated * 100,
        2
    ),

    "final_synthetic_records":
        len(synthetic),

    "total_columns":
        len(synthetic.columns),

    "modelled_features":
        len(FEATURES),

    "derived_clinical_features": 3,

    "missing_values": int(
        synthetic.isna().sum().sum()
    ),

    "duplicate_patient_ids": int(
        synthetic["patient_id"]
        .duplicated().sum()
    ),

    "duplicate_profiles":
        profile_duplicates,

    "normal_marker_records":
        normal_count,

    "abnormal_marker_records":
        abnormal_count,

    "abnormal_marker_percentage":
        abnormal_rate,

    "validation_checks":
        checks,

    "model_sha256": hashlib.sha256(
        MODEL.read_bytes()
    ).hexdigest(),

    "dataset_sha256": hashlib.sha256(
        DATASET_FILE.read_bytes()
    ).hexdigest(),

    "validation_data_used": False,

    "test_data_used": False,

    "clinical_validation_completed": False,

    "privacy_guarantee": False,

    "status": "generated"
}

with open(
    REPORTS / "06_generation_report.json",
    "w"
) as file:

    json.dump(
        report,
        file,
        indent=4
    )


# 21. Final output

print("\n" + "=" * 60)
print("PHASE 6 - FINAL RESULTS")
print("=" * 60)

print(
    json.dumps(
        report,
        indent=4
    )
)

print("\nFIRST FIVE SYNTHETIC RECORDS")

print(
    synthetic[
        [
            "patient_id",
            "age_years",
            "sex",
            "serum_creatinine_mg_dl",
            "egfr_ml_min_1_73m2",
            "uacr_mg_g",
            "kidney_marker_abnormal"
        ]
    ].head().to_string(index=False)
)

print("\nSynthetic dataset shape:",
      synthetic.shape)

print("\nPHASE 6 - GENERATION COMPLETED")

print("Dataset saved in:", DATASET_FILE)

print("Reports saved in:", REPORTS)