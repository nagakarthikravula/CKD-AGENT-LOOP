from pathlib import Path
import pandas as pd
import numpy as np
import json
import hashlib

from scipy.stats import rankdata, norm

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt


# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

INPUT = (
    ROOT / "outputs" / "phase_03"
    / "real_train.csv"
)

OUTPUT = ROOT / "outputs" / "phase_05"
REPORTS = ROOT / "reports"
MODELS = OUTPUT / "models"

OUTPUT.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)
MODELS.mkdir(parents=True, exist_ok=True)

SEED = 42

print("=" * 60)
print("PHASE 5 - GAUSSIAN COPULA MODELLING")
print("=" * 60)


# 2. Load real training data

df = pd.read_csv(INPUT)

print("\nTraining dataset shape:", df.shape)


# 3. Define copula features

FEATURES = [
    "age_years",
    "sex",
    "serum_creatinine_mg_dl",
    "bun_mg_dl",
    "serum_albumin_g_dl",
    "urine_albumin_ug_ml",
    "urine_creatinine_mg_dl",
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

CATEGORICAL_FEATURES = [
    "sex",
    "hypertension_history",
    "diabetes_history"
]

TARGET = "kidney_marker_abnormal"

missing_columns = [
    col for col in FEATURES
    if col not in df.columns
]

if missing_columns:

    raise ValueError(
        f"Missing features: {missing_columns}"
    )


# 4. Select complete cases

complete_mask = df[FEATURES].notna().all(
    axis=1
)

complete = df.loc[
    complete_mask
].copy()

incomplete = df.loc[
    ~complete_mask
].copy()

if len(complete) < 2:

    raise ValueError(
        "Insufficient complete records"
    )

print("\nComplete records:", len(complete))
print("Incomplete records:", len(incomplete))

print(
    "Complete case percentage:",
    round(len(complete) / len(df) * 100, 2)
)


# 5. Encode categorical features

model_data = complete[FEATURES].copy()

model_data["sex"] = model_data["sex"].map({
    "female": 0,
    "male": 1
})

for feature in FEATURES:

    model_data[feature] = pd.to_numeric(
        model_data[feature],
        errors="raise"
    )

for feature in CATEGORICAL_FEATURES:

    if not model_data[feature].isin([0, 1]).all():

        raise ValueError(
            f"Invalid categories in {feature}"
        )

if not np.isfinite(
    model_data.to_numpy(dtype=float)
).all():

    raise ValueError(
        "Non-finite values found"
    )

constant_features = [
    feature for feature in FEATURES
    if model_data[feature].nunique() < 2
]

if constant_features:

    raise ValueError(
        f"Constant features: {constant_features}"
    )

print("\nCategorical encoding completed.")


# 6. Prepare empirical marginal distributions

marginals = {}

for feature in FEATURES:

    marginals[feature] = np.sort(
        model_data[feature].to_numpy(
            dtype=float
        )
    )

print("Empirical marginal distributions saved.")


# 7. Rank and Gaussian transformation

n = len(model_data)

gaussian_data = np.zeros(
    (n, len(FEATURES)),
    dtype=float
)

for index, feature in enumerate(FEATURES):

    values = model_data[
        feature
    ].to_numpy(dtype=float)

    # Average ranks handle tied values.

    ranks = rankdata(
        values,
        method="average"
    )

    # Convert ranks to probabilities.

    uniform = (
        ranks - 0.5
    ) / n

    # Avoid infinite Gaussian values.

    uniform = np.clip(
        uniform,
        1e-6,
        1 - 1e-6
    )

    # Inverse standard normal CDF.

    gaussian_data[:, index] = norm.ppf(
        uniform
    )

if not np.isfinite(gaussian_data).all():

    raise ValueError(
        "Invalid Gaussian transformation"
    )

print(
    "\nGaussian transformed shape:",
    gaussian_data.shape
)


# 8. Calculate correlation matrix

correlation = np.corrcoef(
    gaussian_data,
    rowvar=False
)

correlation = (
    correlation + correlation.T
) / 2

np.fill_diagonal(
    correlation,
    1.0
)

if not np.isfinite(correlation).all():

    raise ValueError(
        "Invalid correlation matrix"
    )

print(
    "Correlation matrix shape:",
    correlation.shape
)


# 9. Positive definite correction

original_eigenvalues = np.linalg.eigvalsh(
    correlation
)

minimum_before = float(
    original_eigenvalues.min()
)

eigenvalues, eigenvectors = np.linalg.eigh(
    correlation
)

eigenvalues = np.maximum(
    eigenvalues,
    1e-8
)

corrected = (
    eigenvectors
    @ np.diag(eigenvalues)
    @ eigenvectors.T
)

# Normalize to a correlation matrix.

diagonal = np.sqrt(
    np.diag(corrected)
)

corrected = corrected / np.outer(
    diagonal,
    diagonal
)

corrected = (
    corrected + corrected.T
) / 2

np.fill_diagonal(
    corrected,
    1.0
)

minimum_after = float(
    np.linalg.eigvalsh(
        corrected
    ).min()
)

print(
    "\nMinimum eigenvalue before correction:",
    minimum_before
)

print(
    "Minimum eigenvalue after correction:",
    minimum_after
)


# 10. Validate fitted correlation matrix

checks = {
    "correct_dimensions": bool(
        corrected.shape == (
            len(FEATURES),
            len(FEATURES)
        )
    ),

    "symmetric_matrix": bool(
        np.allclose(
            corrected,
            corrected.T
        )
    ),

    "unit_diagonal": bool(
        np.allclose(
            np.diag(corrected),
            1.0
        )
    ),

    "finite_values": bool(
        np.isfinite(corrected).all()
    ),

    "positive_definite": bool(
        minimum_after > 0
    )
}

try:

    np.linalg.cholesky(corrected)

    checks["cholesky_decomposition"] = True

except np.linalg.LinAlgError:

    checks["cholesky_decomposition"] = False

print("\nMODEL VALIDATION CHECKS")

for name, passed in checks.items():

    print(
        f"{name}: "
        f"{'PASS' if passed else 'FAIL'}"
    )

if not all(checks.values()):

    raise ValueError(
        "Copula model validation failed"
    )


# 11. Save fitted statistical model

MODEL_FILE = (
    MODELS / "gaussian_copula_model.npz"
)

np.savez_compressed(
    MODEL_FILE,
    correlation=corrected,
    feature_names=np.array(FEATURES),
    categorical_features=np.array(
        CATEGORICAL_FEATURES
    ),
    random_seed=np.array([SEED]),
    **{
        f"marginal_{feature}": values
        for feature, values
        in marginals.items()
    }
)

print("\nStatistical model saved.")


# 12. Save correlation matrix

correlation_df = pd.DataFrame(
    corrected,
    index=FEATURES,
    columns=FEATURES
)

correlation_df.to_csv(
    REPORTS / "05_copula_correlation.csv"
)


# 13. Save marginal statistics

marginal_records = []

for feature in FEATURES:

    values = marginals[feature]

    marginal_records.append({
        "feature": feature,

        "feature_type": (
            "categorical"
            if feature in CATEGORICAL_FEATURES
            else "numerical"
        ),

        "records": len(values),

        "mean": float(np.mean(values)),

        "std": float(
            np.std(values, ddof=1)
        ),

        "min": float(np.min(values)),

        "median": float(
            np.median(values)
        ),

        "max": float(np.max(values))
    })

pd.DataFrame(
    marginal_records
).to_csv(
    REPORTS / "05_marginal_statistics.csv",
    index=False
)


# 14. Save fitting participant manifest

complete[
    ["participant_id"]
].to_csv(
    REPORTS / "05_fitting_manifest.csv",
    index=False
)


# 15. Save correlation heatmap

fig, ax = plt.subplots(
    figsize=(15, 12)
)

image = ax.imshow(
    corrected,
    cmap="coolwarm",
    vmin=-1,
    vmax=1
)

ax.set_xticks(
    range(len(FEATURES))
)

ax.set_yticks(
    range(len(FEATURES))
)

ax.set_xticklabels(
    FEATURES,
    rotation=90,
    fontsize=8
)

ax.set_yticklabels(
    FEATURES,
    fontsize=8
)

for i in range(len(FEATURES)):

    for j in range(len(FEATURES)):

        ax.text(
            j,
            i,
            f"{corrected[i, j]:.2f}",
            ha="center",
            va="center",
            fontsize=6
        )

fig.colorbar(image, ax=ax)

ax.set_title(
    "Gaussian Copula Latent Correlation Matrix"
)

fig.tight_layout()

fig.savefig(
    OUTPUT / "copula_correlation_heatmap.png",
    dpi=200
)

plt.close(fig)


# 16. Dataset fingerprint

input_hash = hashlib.sha256(
    INPUT.read_bytes()
).hexdigest()


# 17. Selection bias statistics

full_marker_rate = float(
    df[TARGET].mean()
)

complete_marker_rate = float(
    complete[TARGET].mean()
)

incomplete_marker_rate = (
    float(incomplete[TARGET].mean())
    if len(incomplete)
    else None
)


# 18. Generate model metadata

report = {
    "model_type": "Gaussian Copula",

    "implementation": "Custom NumPy and SciPy",

    "marginal_type": "Empirical",

    "categorical_method":
        "Binary encoding with average ranks",

    "training_input": "real_train.csv",

    "training_input_sha256": input_hash,

    "total_training_records": len(df),

    "fitting_records": len(complete),

    "excluded_incomplete_records": len(incomplete),

    "complete_case_percentage": round(
        len(complete) / len(df) * 100,
        2
    ),

    "features": FEATURES,

    "categorical_features": CATEGORICAL_FEATURES,

    "feature_count": len(FEATURES),

    "correlation_matrix_shape": list(
        corrected.shape
    ),

    "minimum_eigenvalue_before": minimum_before,

    "minimum_eigenvalue_after": minimum_after,

    "matrix_correction_max_change": float(
        np.max(
            np.abs(corrected - correlation)
        )
    ),

    "full_training_abnormal_rate": full_marker_rate,

    "complete_case_abnormal_rate":
        complete_marker_rate,

    "incomplete_case_abnormal_rate":
        incomplete_marker_rate,

    "random_seed": SEED,

    "model_validation_checks": checks,

    "validation_data_used": False,

    "test_data_used": False,

    "imputation_performed": False,

    "synthetic_records_generated": 0,

    "privacy_guarantee": False,

    "status": "fitted"
}

with open(
    REPORTS / "05_copula_model_report.json",
    "w"
) as file:

    json.dump(
        report,
        file,
        indent=4
    )


# 19. Final output

print("\n" + "=" * 60)
print("PHASE 5 - FINAL RESULTS")
print("=" * 60)

print(
    json.dumps(
        report,
        indent=4
    )
)

print("\nPHASE 5 - MODEL FITTING COMPLETED")

print("Model saved in:", MODEL_FILE)
print("Reports saved in:", REPORTS)