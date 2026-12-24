from pathlib import Path
import pandas as pd
import numpy as np
import json

from scipy.stats import ks_2samp
from scipy.stats import wasserstein_distance
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import seaborn as sns


# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

OUTPUT = ROOT / "outputs" / "phase_08"
REPORTS = ROOT / "reports"
PLOTS = OUTPUT / "plots"

for folder in [OUTPUT, REPORTS, PLOTS]:
    folder.mkdir(parents=True, exist_ok=True)

SEED = 42

EGFR = "egfr_ml_min_1_73m2"
UACR = "uacr_mg_g"
SCR = "serum_creatinine_mg_dl"
TARGET = "kidney_marker_abnormal"

print("=" * 60)
print("PHASE 8 - SYNTHETIC DATA QUALITY EVALUATION")
print("=" * 60)


# 2. Load datasets

real = pd.read_csv(
    ROOT / "outputs" / "phase_03"
    / "real_train.csv"
)

synthetic = pd.read_csv(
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
    REPORTS / "05_copula_model_report.json"
) as file:

    model_report = json.load(file)

FEATURES = model_report["features"]

complete = real.dropna(
    subset=FEATURES
).copy()

references = {
    "full_training": real,
    "complete_case": complete
}

print("\nFull training records:", len(real))
print("Complete-case records:", len(complete))
print("Synthetic baseline records:", len(synthetic))
print("Longitudinal records:", len(longitudinal))


# 3. Define evaluation features

CATEGORICAL = [
    "sex",
    "hypertension_history",
    "diabetes_history",
    TARGET
]

NUMERIC = [
    feature for feature in FEATURES
    if feature not in CATEGORICAL
] + [EGFR, UACR]


# 4. Numerical distribution evaluation

numerical_results = []

for reference_name, reference in references.items():

    for feature in NUMERIC:

        r = reference[feature].dropna().to_numpy()
        s = synthetic[feature].dropna().to_numpy()

        ks = ks_2samp(r, s)

        wd = wasserstein_distance(r, s)

        real_std = np.std(r, ddof=1)

        normalized_wd = (
            wd / real_std
            if real_std > 0
            else np.nan
        )

        numerical_results.append({

            "reference": reference_name,

            "feature": feature,

            "real_count": len(r),

            "synthetic_count": len(s),

            "real_mean": np.mean(r),

            "synthetic_mean": np.mean(s),

            "real_median": np.median(r),

            "synthetic_median": np.median(s),

            "real_std": real_std,

            "synthetic_std": np.std(s, ddof=1),

            "ks_statistic": ks.statistic,

            "ks_similarity": 1 - ks.statistic,

            "wasserstein_distance": wd,

            "normalized_wasserstein": normalized_wd
        })

numeric_report = pd.DataFrame(
    numerical_results
)

numeric_report.to_csv(
    REPORTS / "08_numerical_quality.csv",
    index=False
)

print("\nNUMERICAL QUALITY")

print(
    numeric_report[
        [
            "reference",
            "feature",
            "ks_statistic",
            "normalized_wasserstein"
        ]
    ].round(4).to_string(index=False)
)


# 5. Extreme percentile comparison

percentile_results = []

for reference_name, reference in references.items():

    for feature in NUMERIC:

        r = reference[feature].dropna()
        s = synthetic[feature].dropna()

        for percentile in [1, 5, 25, 50, 75, 95, 99]:

            percentile_results.append({

                "reference": reference_name,

                "feature": feature,

                "percentile": percentile,

                "real_value": r.quantile(
                    percentile / 100
                ),

                "synthetic_value": s.quantile(
                    percentile / 100
                )
            })

pd.DataFrame(percentile_results).to_csv(
    REPORTS / "08_percentile_comparison.csv",
    index=False
)


# 6. Categorical distribution evaluation

categorical_results = []

for reference_name, reference in references.items():

    for feature in CATEGORICAL:

        r = reference[feature].dropna()
        s = synthetic[feature].dropna()

        if feature != "sex":

            r = r.astype(int)
            s = s.astype(int)

        real_prob = r.value_counts(normalize=True)

        synthetic_prob = s.value_counts(normalize=True)

        categories = real_prob.index.union(
            synthetic_prob.index
        )

        real_prob = real_prob.reindex(
            categories,
            fill_value=0
        )

        synthetic_prob = synthetic_prob.reindex(
            categories,
            fill_value=0
        )

        tvd = 0.5 * np.abs(
            real_prob - synthetic_prob
        ).sum()

        categorical_results.append({

            "reference": reference_name,

            "feature": feature,

            "total_variation_distance": float(tvd),

            "categorical_similarity": float(1 - tvd),

            "real_missing_percentage":
                float(reference[feature].isna().mean() * 100)
        })

categorical_report = pd.DataFrame(
    categorical_results
)

categorical_report.to_csv(
    REPORTS / "08_categorical_quality.csv",
    index=False
)

print("\nCATEGORICAL QUALITY")

print(
    categorical_report.round(4)
    .to_string(index=False)
)


# 7. Correlation evaluation

correlation_results = []

for reference_name, reference in references.items():

    for method in ["pearson", "spearman"]:

        real_corr = reference[NUMERIC].corr(
            method=method
        )

        synthetic_corr = synthetic[NUMERIC].corr(
            method=method
        )

        difference = (
            real_corr - synthetic_corr
        ).abs()

        upper = np.triu_indices(
            len(NUMERIC),
            k=1
        )

        errors = difference.to_numpy()[upper]

        correlation_results.append({

            "reference": reference_name,

            "method": method,

            "mean_absolute_correlation_error":
                float(np.nanmean(errors)),

            "maximum_correlation_error":
                float(np.nanmax(errors))
        })

        difference.to_csv(
            REPORTS
            / f"08_{reference_name}_{method}_error.csv"
        )

correlation_report = pd.DataFrame(
    correlation_results
)

correlation_report.to_csv(
    REPORTS / "08_correlation_quality.csv",
    index=False
)

print("\nCORRELATION QUALITY")

print(
    correlation_report.round(4)
    .to_string(index=False)
)


# 8. Selection bias comparison

selection_report = pd.DataFrame([

    {
        "dataset": "full_training",
        "records": len(real),
        "mean_age": real["age_years"].mean(),
        "abnormal_marker_percentage":
            real[TARGET].mean() * 100
    },

    {
        "dataset": "complete_case",
        "records": len(complete),
        "mean_age": complete["age_years"].mean(),
        "abnormal_marker_percentage":
            complete[TARGET].mean() * 100
    },

    {
        "dataset": "synthetic",
        "records": len(synthetic),
        "mean_age": synthetic["age_years"].mean(),
        "abnormal_marker_percentage":
            synthetic[TARGET].mean() * 100
    }
])

selection_report.to_csv(
    REPORTS / "08_selection_bias_comparison.csv",
    index=False
)

print("\nSELECTION BIAS COMPARISON")

print(
    selection_report.round(4)
    .to_string(index=False)
)


# 9. Privacy-related similarity screening

def encode_profiles(df):

    result = df[FEATURES].copy()

    result["sex"] = result["sex"].map({
        "female": 0,
        "male": 1
    })

    return result.astype(float)


real_profiles = encode_profiles(complete)

synthetic_profiles = encode_profiles(synthetic)


# Exact matches against complete training records

real_unique = real_profiles.drop_duplicates()

exact_matches = synthetic_profiles.merge(
    real_unique,
    on=FEATURES,
    how="inner"
)

exact_match_count = len(exact_matches)


# Standardization fitted only on real fitting data

scaler = StandardScaler()

real_scaled = scaler.fit_transform(
    real_profiles
)

synthetic_scaled = scaler.transform(
    synthetic_profiles
)


# Synthetic-to-real nearest neighbor distance

neighbors = NearestNeighbors(
    n_neighbors=2
)

neighbors.fit(real_scaled)

synthetic_distances, _ = neighbors.kneighbors(
    synthetic_scaled,
    n_neighbors=1
)

dcr = synthetic_distances[:, 0]


# Real-to-real nearest neighbor reference
# Exclude each record's self-match.

real_distances, _ = neighbors.kneighbors(
    real_scaled,
    n_neighbors=2
)

real_reference_dcr = real_distances[:, 1]

privacy_report = {

    "exact_real_profile_matches":
        int(exact_match_count),

    "synthetic_to_real_dcr_min":
        float(np.min(dcr)),

    "synthetic_to_real_dcr_p05":
        float(np.percentile(dcr, 5)),

    "synthetic_to_real_dcr_median":
        float(np.median(dcr)),

    "real_to_real_dcr_p05":
        float(np.percentile(real_reference_dcr, 5)),

    "real_to_real_dcr_median":
        float(np.median(real_reference_dcr)),

    "privacy_guarantee": False,

    "formal_privacy_audit_completed": False
}

with open(
    REPORTS / "08_privacy_screening.json",
    "w"
) as file:

    json.dump(
        privacy_report,
        file,
        indent=4
    )

print("\nPRIVACY SCREENING")

print(json.dumps(privacy_report, indent=4))


# 10. Clinical formula consistency

def calculate_egfr(df):

    female = df["sex"].to_numpy() == "female"

    kappa = np.where(female, 0.7, 0.9)

    alpha = np.where(
        female, -0.241, -0.302
    )

    factor = np.where(
        female, 1.012, 1.0
    )

    ratio = df[SCR].to_numpy() / kappa

    return (
        142
        * np.minimum(ratio, 1) ** alpha
        * np.maximum(ratio, 1) ** (-1.2)
        * 0.9938 ** df["age_years"].to_numpy()
        * factor
    )


def clinical_checks(df):

    expected_uacr = (
        df["urine_albumin_ug_ml"]
        / df["urine_creatinine_mg_dl"]
        * 100
    )

    expected_target = (
        (df[EGFR] < 60)
        | (df[UACR] >= 30)
    ).astype(int)

    return {

        "no_missing_measurements": bool(
            df.notna().all().all()
        ),

        "positive_creatinine": bool(
            (df[SCR] > 0).all()
        ),

        "positive_urine_creatinine": bool(
            (df["urine_creatinine_mg_dl"] > 0).all()
        ),

        "positive_egfr": bool(
            (df[EGFR] > 0).all()
        ),

        "non_negative_uacr": bool(
            (df[UACR] >= 0).all()
        ),

        "blood_pressure_consistency": bool(
            (
                df["systolic_bp_mmhg"]
                > df["diastolic_bp_mmhg"]
            ).all()
        ),

        "egfr_formula_consistency": bool(
            np.allclose(
                df[EGFR],
                calculate_egfr(df),
                atol=0.0001,
                rtol=0
            )
        ),

        "uacr_formula_consistency": bool(
            np.allclose(
                df[UACR],
                expected_uacr,
                atol=0.0001,
                rtol=0
            )
        ),

        "target_consistency": bool(
            (df[TARGET] == expected_target).all()
        )
    }


baseline_checks = clinical_checks(synthetic)

longitudinal_checks = clinical_checks(
    longitudinal
)

print("\nBASELINE CONSISTENCY CHECKS")

for name, passed in baseline_checks.items():

    print(
        f"{name}: "
        f"{'PASS' if passed else 'FAIL'}"
    )


# 11. Longitudinal integrity

ordered = longitudinal.sort_values(
    ["patient_id", "month"]
).reset_index(drop=True)

grouped = ordered.groupby("patient_id")

expected_next = grouped[EGFR].shift(-1)

expected_12m = grouped[EGFR].shift(-2)

label_check = ordered[
    ["patient_id", "month"]
].merge(
    labels,
    on=["patient_id", "month"],
    how="left",
    validate="one_to_one"
)

baseline_visit = ordered[
    ordered["month"] == 0
].set_index("patient_id")

baseline_reference = synthetic.set_index(
    "patient_id"
)

baseline_visit = baseline_visit.reindex(
    baseline_reference.index
)

baseline_preserved = bool(

    np.allclose(
        baseline_visit[NUMERIC],
        baseline_reference[NUMERIC],
        atol=1e-8,
        rtol=0
    )

    and baseline_visit[CATEGORICAL].equals(
        baseline_reference[CATEGORICAL]
    )
)

expected_next_marker = grouped[TARGET].shift(-1)

expected_12m_marker = grouped[TARGET].shift(-2)

expected_decline = np.where(
    expected_12m.notna(),
    (expected_12m <= ordered[EGFR] * 0.80).astype(int),
    np.nan
)

temporal_checks = {

    "unique_patient_month": bool(
        not ordered.duplicated(
            ["patient_id", "month"]
        ).any()
    ),

    "five_visits_per_patient": bool(
        (grouped.size() == 5).all()
    ),

    "correct_visit_schedule": bool(
        grouped["month"].apply(tuple)
        .apply(lambda x: x == (0, 6, 12, 18, 24))
        .all()
    ),

    "baseline_preserved": baseline_preserved,

    "correct_next_visit_labels": bool(
        np.allclose(
            label_check["next_visit_egfr"],
            expected_next,
            equal_nan=True
        )
    ),

    "correct_12_month_labels": bool(
        np.allclose(
            label_check["egfr_12_months_ahead"],
            expected_12m,
            equal_nan=True
        )
    ),

    "correct_next_marker_labels": bool(
        np.allclose(
            label_check["next_visit_marker_abnormal"],
            expected_next_marker,
            equal_nan=True
        )
    ),

    "correct_12_month_marker_labels": bool(
        np.allclose(
            label_check["marker_12_months_ahead"],
            expected_12m_marker,
            equal_nan=True
        )
    ),

    "correct_decline_labels": bool(
        np.allclose(
            label_check["simulated_12m_decline_20pct"],
            expected_decline,
            equal_nan=True
        )
    )
}

print("\nTEMPORAL INTEGRITY CHECKS")

for name, passed in temporal_checks.items():

    print(
        f"{name}: "
        f"{'PASS' if passed else 'FAIL'}"
    )


# 12. Check numerical boundary concentration

with open(
    REPORTS / "07_simulation_report.json"
) as file:

    simulation_report = json.load(file)

bounds = simulation_report[
    "numerical_safety_bounds"
]

boundary_results = []

for month, visit in longitudinal.groupby("month"):

    for feature, (lower, upper) in bounds.items():

        values = visit[feature].to_numpy()

        boundary_results.append({

            "month": int(month),

            "feature": feature,

            "lower_boundary_count": int(
                np.isclose(values, lower).sum()
            ),

            "upper_boundary_count": int(
                np.isclose(values, upper).sum()
            ),

            "outside_boundary_count": int(
                (
                    (values < lower)
                    | (values > upper)
                ).sum()
            )
        })

pd.DataFrame(boundary_results).to_csv(
    REPORTS / "08_boundary_analysis.csv",
    index=False
)


# 13. Visual distribution comparisons

sns.set_theme(style="whitegrid")

plot_features = [
    "age_years",
    SCR,
    EGFR,
    UACR,
    "bmi_kg_m2",
    "hba1c_pct",
    "glucose_mg_dl",
    "systolic_bp_mmhg",
    "diastolic_bp_mmhg"
]

for feature in plot_features:

    plt.figure(figsize=(9, 5))

    r = real[feature].dropna()
    s = synthetic[feature].dropna()

    # Log transformation for highly skewed markers.

    if feature in [SCR, UACR]:

        r = np.log1p(r)
        s = np.log1p(s)

        xlabel = f"log1p({feature})"

    else:

        xlabel = feature

    bins = np.histogram_bin_edges(
        np.concatenate([r, s]),
        bins=40
    )

    plt.hist(
        r,
        bins=bins,
        density=True,
        alpha=0.5,
        label="Real training"
    )

    plt.hist(
        s,
        bins=bins,
        density=True,
        alpha=0.5,
        label="Synthetic"
    )

    plt.xlabel(xlabel)
    plt.ylabel("Density")
    plt.title(f"Real vs Synthetic: {feature}")
    plt.legend()
    plt.tight_layout()

    plt.savefig(
        PLOTS / f"distribution_{feature}.png",
        dpi=200
    )

    plt.close()


# 14. Correlation difference heatmap

difference = (
    real[NUMERIC].corr(method="spearman")
    - synthetic[NUMERIC].corr(method="spearman")
).abs()

plt.figure(figsize=(15, 12))

sns.heatmap(
    difference,
    annot=True,
    fmt=".2f",
    cmap="YlOrRd",
    vmin=0,
    vmax=1
)

plt.title("Absolute Spearman Correlation Error")
plt.tight_layout()

plt.savefig(
    PLOTS / "correlation_error_heatmap.png",
    dpi=200
)

plt.close()


# 15. KS statistic visualization

full_numeric = numeric_report[
    numeric_report["reference"] == "full_training"
].copy()

full_numeric = full_numeric.sort_values(
    "ks_statistic"
)

plt.figure(figsize=(10, 8))

plt.barh(
    full_numeric["feature"],
    full_numeric["ks_statistic"]
)

plt.axvline(
    0.10,
    linestyle="--",
    label="POC review threshold"
)

plt.xlabel("KS Statistic")
plt.title("Numerical Distribution Quality")
plt.legend()
plt.tight_layout()

plt.savefig(
    PLOTS / "ks_statistic_comparison.png",
    dpi=200
)

plt.close()


# 16. Nearest-neighbor distance visualization

plt.figure(figsize=(9, 5))

bins = np.histogram_bin_edges(
    np.concatenate([dcr, real_reference_dcr]),
    bins=40
)

plt.hist(
    dcr,
    bins=bins,
    density=True,
    alpha=0.5,
    label="Synthetic to real"
)

plt.hist(
    real_reference_dcr,
    bins=bins,
    density=True,
    alpha=0.5,
    label="Real to real"
)

plt.xlabel("Standardized nearest-neighbor distance")
plt.ylabel("Density")
plt.title("Privacy-related Similarity Screening")
plt.legend()
plt.tight_layout()

plt.savefig(
    PLOTS / "nearest_neighbor_distance.png",
    dpi=200
)

plt.close()


# 17. Engineering quality thresholds
# These are POC targets, not clinical standards.

THRESHOLDS = {
    "mean_ks_statistic_max": 0.10,
    "individual_ks_statistic_max": 0.20,
    "mean_spearman_error_max": 0.10,
    "categorical_tvd_max": 0.10,
    "marker_rate_difference_max_pp": 3.0
}

mean_ks = float(
    full_numeric["ks_statistic"].mean()
)

max_ks = float(
    full_numeric["ks_statistic"].max()
)

spearman_error = float(

    correlation_report.loc[
        (
            correlation_report["reference"]
            == "full_training"
        )
        &
        (
            correlation_report["method"]
            == "spearman"
        ),
        "mean_absolute_correlation_error"
    ].iloc[0]
)

full_categorical = categorical_report[
    categorical_report["reference"]
    == "full_training"
]

max_tvd = float(
    full_categorical[
        "total_variation_distance"
    ].max()
)

marker_difference = float(
    abs(
        real[TARGET].mean()
        - synthetic[TARGET].mean()
    ) * 100
)

quality_gates = {

    "mean_ks": bool(
        mean_ks <= THRESHOLDS[
            "mean_ks_statistic_max"
        ]
    ),

    "maximum_ks": bool(
        max_ks <= THRESHOLDS[
            "individual_ks_statistic_max"
        ]
    ),

    "spearman_preservation": bool(
        spearman_error <= THRESHOLDS[
            "mean_spearman_error_max"
        ]
    ),

    "categorical_similarity": bool(
        max_tvd <= THRESHOLDS[
            "categorical_tvd_max"
        ]
    ),

    "marker_rate_similarity": bool(
        marker_difference <= THRESHOLDS[
            "marker_rate_difference_max_pp"
        ]
    ),

    "baseline_integrity": bool(
        all(baseline_checks.values())
    ),

    "longitudinal_integrity": bool(
        all(longitudinal_checks.values())
    ),

    "temporal_integrity": bool(
        all(temporal_checks.values())
    ),

    "no_exact_training_profile_matches": bool(
        exact_match_count == 0
    )
}


# 18. Final quality report

report = {

    "real_training_records": len(real),

    "complete_case_records": len(complete),

    "synthetic_baseline_records": len(synthetic),

    "longitudinal_records": len(longitudinal),

    "numeric_features_evaluated": len(NUMERIC),

    "categorical_features_evaluated":
        len(CATEGORICAL),

    "mean_ks_statistic": mean_ks,

    "mean_ks_similarity": 1 - mean_ks,

    "maximum_ks_statistic": max_ks,

    "mean_spearman_correlation_error":
        spearman_error,

    "maximum_categorical_tvd": max_tvd,

    "abnormal_marker_rate_difference_pp":
        marker_difference,

    "quality_thresholds": THRESHOLDS,

    "quality_gates": quality_gates,

    "quality_gates_passed": int(
        sum(quality_gates.values())
    ),

    "total_quality_gates": len(quality_gates),

    "baseline_consistency": baseline_checks,

    "longitudinal_consistency": longitudinal_checks,

    "temporal_consistency": temporal_checks,

    "privacy_screening": privacy_report,

    "plots_generated": len(
        list(PLOTS.glob("*.png"))
    ),

    "validation_data_used": False,

    "test_data_used": False,

    "clinical_validation_completed": False,

    "real_longitudinal_calibration_completed": False,

    "ml_utility_evaluation_completed": False,

    "status": (
        "POC_QUALITY_GATES_PASSED"
        if all(quality_gates.values())
        else "REVIEW_REQUIRED"
    )
}

with open(
    REPORTS / "08_quality_report.json",
    "w"
) as file:

    json.dump(
        report,
        file,
        indent=4
    )


# 19. Final output

print("\n" + "=" * 60)
print("PHASE 8 - FINAL QUALITY RESULTS")
print("=" * 60)

print(json.dumps(report, indent=4))

print("\nQUALITY GATES")

for name, passed in quality_gates.items():

    print(
        f"{name}: "
        f"{'PASS' if passed else 'REVIEW'}"
    )

print("\nPHASE 8 - EVALUATION COMPLETED")

print("Quality status:", report["status"])

print("Reports saved in:", REPORTS)

print("Plots saved in:", PLOTS)