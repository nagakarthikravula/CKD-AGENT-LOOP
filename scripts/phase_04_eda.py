from pathlib import Path
import pandas as pd
import numpy as np
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import seaborn as sns
import json

# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

INPUT = (
    ROOT / "outputs" / "phase_03"
    / "real_train.csv"
)

OUTPUT = ROOT / "outputs" / "phase_04"
REPORTS = ROOT / "reports"
PLOTS = OUTPUT / "plots"

OUTPUT.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)
PLOTS.mkdir(parents=True, exist_ok=True)

print("=" * 60)
print("PHASE 4 - EXPLORATORY DATA ANALYSIS")
print("=" * 60)

# 2. Load training dataset only

df = pd.read_csv(INPUT)

TARGET = "kidney_marker_abnormal"

print("\nTraining dataset shape:", df.shape)

# 3. Define numerical features

numeric_features = [
    "age_years",
    "serum_creatinine_mg_dl",
    "bun_mg_dl",
    "serum_albumin_g_dl",
    "urine_albumin_ug_ml",
    "urine_creatinine_mg_dl",
    "uacr_mg_g",
    "bmi_kg_m2",
    "hba1c_pct",
    "glucose_mg_dl",
    "potassium_mmol_l",
    "sodium_mmol_l",
    "uric_acid_mg_dl",
    "systolic_bp_mmhg",
    "diastolic_bp_mmhg",
    "egfr_ml_min_1_73m2"
]

categorical_features = [
    "sex",
    "hypertension_history",
    "diabetes_history"
]

# Verify feature availability

required = (
    numeric_features
    + categorical_features
    + [TARGET]
)

missing_columns = [
    col for col in required
    if col not in df.columns
]

if missing_columns:
    raise ValueError(
        f"Missing columns: {missing_columns}"
    )

# 4. Missing value analysis

missing_report = pd.DataFrame({
    "feature": df.columns,
    "missing_count": df.isna().sum().values,
    "missing_percentage": (
        df.isna().mean() * 100
    ).round(2).values
})

missing_report = missing_report.sort_values(
    "missing_percentage",
    ascending=False
)

missing_report.to_csv(
    REPORTS / "04_missing_values.csv",
    index=False
)

print("\nMISSING VALUE ANALYSIS")

print(
    missing_report.to_string(index=False)
)

# 5. Descriptive statistics

statistics = df[numeric_features].describe(
    percentiles=[
        0.01, 0.05, 0.25,
        0.50, 0.75, 0.95, 0.99
    ]
).T

statistics["median"] = df[
    numeric_features
].median()

statistics["variance"] = df[
    numeric_features
].var()

statistics["skewness"] = df[
    numeric_features
].skew()

statistics["kurtosis"] = df[
    numeric_features
].kurt()

statistics["missing_count"] = df[
    numeric_features
].isna().sum()

statistics.to_csv(
    REPORTS / "04_descriptive_statistics.csv"
)

print("\nDESCRIPTIVE STATISTICS")

print(
    statistics[
        ["mean", "std", "min",
         "median", "max", "skewness"]
    ].round(3).to_string()
)

# 6. Categorical distribution analysis

category_records = []

for feature in categorical_features + [TARGET]:

    counts = df[feature].value_counts(
        dropna=False
    )

    for category, count in counts.items():

        category_records.append({
            "feature": feature,
            "category": (
                "MISSING"
                if pd.isna(category)
                else str(category)
            ),
            "count": int(count),
            "percentage": round(
                count / len(df) * 100,
                2
            )
        })

category_report = pd.DataFrame(
    category_records
)

category_report.to_csv(
    REPORTS / "04_categorical_distributions.csv",
    index=False
)

print("\nCATEGORICAL DISTRIBUTIONS")

print(category_report.to_string(index=False))

# 7. Pearson correlation

pearson = df[numeric_features].corr(
    method="pearson"
)

pearson.to_csv(
    REPORTS / "04_pearson_correlation.csv"
)

# 8. Spearman correlation

spearman = df[numeric_features].corr(
    method="spearman"
)

spearman.to_csv(
    REPORTS / "04_spearman_correlation.csv"
)

# 9. Identify strong correlations

strong_correlations = []

for i, first in enumerate(numeric_features):

    for second in numeric_features[i + 1:]:

        value = spearman.loc[first, second]

        if pd.notna(value) and abs(value) >= 0.5:

            strong_correlations.append({
                "feature_1": first,
                "feature_2": second,
                "spearman_correlation": round(
                    float(value), 4
                )
            })

correlation_report = pd.DataFrame(
    strong_correlations,
    columns=[
        "feature_1",
        "feature_2",
        "spearman_correlation"
    ]
)

correlation_report.to_csv(
    REPORTS / "04_strong_correlations.csv",
    index=False
)

print("\nSTRONG SPEARMAN CORRELATIONS")

print(
    correlation_report.to_string(index=False)
)

# 10. Outlier identification using IQR

outlier_records = []

for feature in numeric_features:

    values = df[feature].dropna()

    q1 = values.quantile(0.25)
    q3 = values.quantile(0.75)

    iqr = q3 - q1

    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr

    outliers = (
        (values < lower)
        | (values > upper)
    )

    count = int(outliers.sum())

    outlier_records.append({
        "feature": feature,
        "q1": float(q1),
        "q3": float(q3),
        "iqr": float(iqr),
        "lower_bound": float(lower),
        "upper_bound": float(upper),
        "outlier_count": count,
        "outlier_percentage": round(
            count / len(values) * 100, 2
        ) if len(values) else 0
    })

outlier_report = pd.DataFrame(
    outlier_records
)

outlier_report.to_csv(
    REPORTS / "04_outlier_analysis.csv",
    index=False
)

# Do not remove outliers automatically.

# 11. Kidney marker group analysis

group_statistics = df.groupby(TARGET)[
    numeric_features
].agg([
    "count", "mean", "median", "std"
])

group_statistics.to_csv(
    REPORTS / "04_marker_group_statistics.csv"
)

# 12. Complete case analysis

# Candidate independent measurements
# for Gaussian Copula modelling.

copula_features = [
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

complete_cases = df.dropna(
    subset=copula_features
)

complete_case_count = len(complete_cases)

complete_case_percentage = round(
    complete_case_count / len(df) * 100,
    2
)

print("\nCOMPLETE CASE ANALYSIS")

print("Training records:", len(df))

print(
    "Candidate copula features:",
    len(copula_features)
)

print(
    "Complete cases:",
    complete_case_count
)

print(
    "Complete case percentage:",
    complete_case_percentage
)

# Compare retained and excluded populations

complete_case_mask = df[
    copula_features
].notna().all(axis=1)

selection_summary = df.assign(
    complete_case=complete_case_mask
).groupby("complete_case").agg(
    records=("participant_id", "count"),
    mean_age=("age_years", "mean"),
    abnormal_marker_rate=(TARGET, "mean")
)

selection_summary.to_csv(
    REPORTS / "04_complete_case_comparison.csv"
)

print("\nCOMPLETE CASE COMPARISON")

print(selection_summary.to_string())

# 13. Visualization settings

sns.set_theme(style="whitegrid")

# 14. Missing values chart

missing_plot = missing_report[
    missing_report["missing_count"] > 0
]

if not missing_plot.empty:

    plt.figure(figsize=(12, 8))

    sns.barplot(
        data=missing_plot,
        x="missing_percentage",
        y="feature"
    )

    plt.title("Training Data Missing Values")
    plt.xlabel("Missing Percentage")
    plt.ylabel("Feature")

    plt.tight_layout()

    plt.savefig(
        PLOTS / "01_missing_values.png",
        dpi=200
    )

    plt.close()

# 15. Feature distribution plots

for feature in numeric_features:

    plt.figure(figsize=(9, 5))

    sns.histplot(
        df[feature].dropna(),
        bins=40,
        kde=True
    )

    plt.title(f"Distribution of {feature}")
    plt.xlabel(feature)
    plt.ylabel("Frequency")

    plt.tight_layout()

    plt.savefig(
        PLOTS / f"distribution_{feature}.png",
        dpi=200
    )

    plt.close()

# 16. Pearson correlation heatmap

plt.figure(figsize=(16, 12))

sns.heatmap(
    pearson,
    annot=True,
    fmt=".2f",
    cmap="coolwarm",
    center=0,
    vmin=-1,
    vmax=1
)

plt.title("Pearson Correlation Matrix")
plt.tight_layout()

plt.savefig(
    PLOTS / "02_pearson_heatmap.png",
    dpi=200
)

plt.close()

# 17. Spearman correlation heatmap

plt.figure(figsize=(16, 12))

sns.heatmap(
    spearman,
    annot=True,
    fmt=".2f",
    cmap="coolwarm",
    center=0,
    vmin=-1,
    vmax=1
)

plt.title("Spearman Correlation Matrix")
plt.tight_layout()

plt.savefig(
    PLOTS / "03_spearman_heatmap.png",
    dpi=200
)

plt.close()

# 18. Kidney marker class distribution

plt.figure(figsize=(7, 5))

sns.countplot(
    data=df,
    x=TARGET
)

plt.xticks(
    [0, 1],
    ["Neither abnormal", "Abnormal"]
)

plt.title("Kidney Screening Marker Distribution")
plt.xlabel("Screening Marker Group")
plt.ylabel("Number of Participants")

plt.tight_layout()

plt.savefig(
    PLOTS / "04_marker_distribution.png",
    dpi=200
)

plt.close()

# 19. Creatinine vs eGFR

plt.figure(figsize=(9, 6))

sns.scatterplot(
    data=df,
    x="serum_creatinine_mg_dl",
    y="egfr_ml_min_1_73m2",
    hue=TARGET,
    alpha=0.5
)

plt.title("Serum Creatinine vs eGFR")
plt.tight_layout()

plt.savefig(
    PLOTS / "05_creatinine_vs_egfr.png",
    dpi=200
)

plt.close()

# 20. Clinical feature boxplots

boxplot_features = [
    "age_years",
    "bmi_kg_m2",
    "serum_creatinine_mg_dl",
    "hba1c_pct",
    "systolic_bp_mmhg",
    "egfr_ml_min_1_73m2"
]

for feature in boxplot_features:

    plt.figure(figsize=(8, 5))

    sns.boxplot(
        data=df,
        x=TARGET,
        y=feature
    )

    plt.title(
        f"{feature} by Kidney Marker Group"
    )

    plt.tight_layout()

    plt.savefig(
        PLOTS / f"boxplot_{feature}.png",
        dpi=200
    )

    plt.close()

# 21. Generate final EDA report

report = {
    "input_dataset": "real_train.csv",
    "training_records": len(df),
    "total_columns": len(df.columns),
    "numerical_features_analyzed": len(
        numeric_features
    ),
    "categorical_features_analyzed": len(
        categorical_features
    ),
    "total_missing_cells": int(
        df.isna().sum().sum()
    ),
    "strong_correlation_pairs": len(
        strong_correlations
    ),
    "candidate_copula_features": copula_features,
    "complete_case_records": complete_case_count,
    "complete_case_percentage": (
        complete_case_percentage
    ),
    "plots_generated": len(
        list(PLOTS.glob("*.png"))
    ),
    "outliers_removed": 0,
    "imputation_performed": False,
    "validation_data_used": False,
    "test_data_used": False
}

with open(
    REPORTS / "04_eda_summary.json", "w"
) as file:

    json.dump(report, file, indent=4)

# 22. Final results

print("\n" + "=" * 60)
print("PHASE 4 - FINAL RESULTS")
print("=" * 60)

print(json.dumps(report, indent=4))

print("\nPHASE 4 - EDA COMPLETED")

print("Plots saved in:", PLOTS)
print("Reports saved in:", REPORTS)