from pathlib import Path
import pandas as pd
import numpy as np
import json
import hashlib

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt


# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

INPUT = (
    ROOT / "outputs" / "phase_06"
    / "synthetic_baseline.csv"
)

OUTPUT = ROOT / "outputs" / "phase_07"
REPORTS = ROOT / "reports"
PLOTS = OUTPUT / "plots"

OUTPUT.mkdir(parents=True, exist_ok=True)
REPORTS.mkdir(parents=True, exist_ok=True)
PLOTS.mkdir(parents=True, exist_ok=True)

SEED = 42
MONTHS = [0, 6, 12, 18, 24]
DT = 0.5

rng = np.random.default_rng(SEED)

EGFR = "egfr_ml_min_1_73m2"
UACR = "uacr_mg_g"
SCR = "serum_creatinine_mg_dl"
TARGET = "kidney_marker_abnormal"

print("=" * 60)
print("PHASE 7 - MONTE CARLO LONGITUDINAL SIMULATION")
print("=" * 60)


# 2. Load synthetic baseline data

baseline = pd.read_csv(INPUT)

n = len(baseline)

assert baseline["patient_id"].is_unique
assert baseline.notna().all().all()

print("\nBaseline patients:", n)
print("Baseline shape:", baseline.shape)


# 3. Calculate eGFR

def calculate_egfr(df):

    scr = df[SCR].to_numpy(dtype=float)

    age = df["age_years"].to_numpy(dtype=float)

    female = df["sex"].to_numpy() == "female"

    kappa = np.where(female, 0.7, 0.9)

    alpha = np.where(
        female, -0.241, -0.302
    )

    factor = np.where(
        female, 1.012, 1.0
    )

    ratio = scr / kappa

    return (
        142
        * np.minimum(ratio, 1) ** alpha
        * np.maximum(ratio, 1) ** (-1.200)
        * 0.9938 ** age
        * factor
    )


# 4. Calculate derived kidney markers

def calculate_markers(df):

    df[EGFR] = calculate_egfr(df).round(4)

    df[UACR] = (
        df["urine_albumin_ug_ml"]
        / df["urine_creatinine_mg_dl"]
        * 100
    ).round(4)

    df[TARGET] = (
        (df[EGFR] < 60)
        | (df[UACR] >= 30)
    ).astype(int)

    return df


# 5. Define simulation assumptions
# These are illustrative POC parameters.
# They are NOT clinically calibrated rates.

PARAMETERS = {
    "base_creatinine_log_growth": 0.005,
    "age_risk_coefficient": 0.015,
    "diabetes_risk_coefficient": 0.020,
    "hypertension_risk_coefficient": 0.015,
    "albuminuria_risk_coefficient": 0.020,
    "low_egfr_risk_coefficient": 0.015,
    "patient_trend_std": 0.020,
    "creatinine_noise": 0.035,
    "urine_albumin_noise": 0.20,
    "urine_creatinine_noise": 0.08,
    "mean_reversion": 0.30
}


# 6. Construct patient-specific trends

age_risk = np.maximum(
    baseline["age_years"].to_numpy() - 50,
    0
) / 30

diabetes = baseline[
    "diabetes_history"
].to_numpy()

hypertension = baseline[
    "hypertension_history"
].to_numpy()

albuminuria = (
    baseline[UACR].to_numpy() >= 30
).astype(float)

low_egfr = (
    baseline[EGFR].to_numpy() < 60
).astype(float)

patient_trend = (
    PARAMETERS["base_creatinine_log_growth"]
    + PARAMETERS["age_risk_coefficient"] * age_risk
    + PARAMETERS["diabetes_risk_coefficient"] * diabetes
    + PARAMETERS["hypertension_risk_coefficient"] * hypertension
    + PARAMETERS["albuminuria_risk_coefficient"] * albuminuria
    + PARAMETERS["low_egfr_risk_coefficient"] * low_egfr
    + rng.normal(
        0,
        PARAMETERS["patient_trend_std"],
        n
    )
)

patient_trend = np.clip(
    patient_trend,
    -0.06,
    0.15
)

print("\nPatient-specific trends generated.")

print(
    "Mean annual creatinine log trend:",
    round(float(patient_trend.mean()), 4)
)


# 7. Stochastic update functions

def multiplicative_update(
    values, drift, volatility
):

    noise = rng.normal(0, 1, n)

    return values * np.exp(
        drift * DT
        + volatility * np.sqrt(DT) * noise
    )


def mean_reverting_update(
    values, anchor, volatility
):

    noise = rng.normal(0, 1, n)

    return (
        values
        + PARAMETERS["mean_reversion"]
        * (anchor - values)
        * DT
        + volatility * np.sqrt(DT) * noise
    )


# 8. Prepare baseline visit

current = baseline.copy()

current["visit_number"] = 0
current["month"] = 0

current["simulation_type"] = (
    "MONTE_CARLO_ASSUMPTION_BASED"
)

visits = [current.copy()]

print("\nVisit 0: baseline saved")


# 9. Generate follow-up visits

for visit_number, month in enumerate(
    MONTHS[1:], start=1
):

    next_visit = current.copy()

    # Age increases with elapsed time.
    # Baseline age 80 is top-coded.

    next_visit["age_years"] = (
        baseline["age_years"] + month / 12
    )

    # Serum creatinine progression

    next_visit[SCR] = multiplicative_update(
        current[SCR].to_numpy(),
        patient_trend,
        PARAMETERS["creatinine_noise"]
    )

    # Urine albumin progression

    albumin_drift = (
        0.01
        + 0.03 * diabetes
        + 0.02 * hypertension
        + 0.03 * albuminuria
    )

    next_visit["urine_albumin_ug_ml"] = (
        multiplicative_update(
            current[
                "urine_albumin_ug_ml"
            ].to_numpy(),
            albumin_drift,
            PARAMETERS["urine_albumin_noise"]
        )
    )

    # Urine creatinine variation

    next_visit["urine_creatinine_mg_dl"] = (
        multiplicative_update(
            current[
                "urine_creatinine_mg_dl"
            ].to_numpy(),
            0,
            PARAMETERS["urine_creatinine_noise"]
        )
    )

    # Blood pressure with shared variation

    shared_bp_noise = rng.normal(0, 1, n)

    next_visit["systolic_bp_mmhg"] = (
        current["systolic_bp_mmhg"]
        + 0.30 * (
            baseline["systolic_bp_mmhg"]
            - current["systolic_bp_mmhg"]
        ) * DT
        + 4 * np.sqrt(DT) * shared_bp_noise
        + rng.normal(0, 2, n)
    )

    next_visit["diastolic_bp_mmhg"] = (
        current["diastolic_bp_mmhg"]
        + 0.30 * (
            baseline["diastolic_bp_mmhg"]
            - current["diastolic_bp_mmhg"]
        ) * DT
        + 2 * np.sqrt(DT) * shared_bp_noise
        + rng.normal(0, 1.5, n)
    )

    # HbA1c variation

    next_visit["hba1c_pct"] = (
        mean_reverting_update(
            current["hba1c_pct"].to_numpy(),
            baseline["hba1c_pct"].to_numpy(),
            0.20
        )
    )

    # Glucose associated with HbA1c change

    hba1c_change = (
        next_visit["hba1c_pct"]
        - current["hba1c_pct"]
    )

    next_visit["glucose_mg_dl"] = (
        mean_reverting_update(
            current["glucose_mg_dl"].to_numpy(),
            baseline["glucose_mg_dl"].to_numpy(),
            6
        )
        + 15 * hba1c_change
    )

    # BUN associated with creatinine change

    creatinine_ratio = (
        next_visit[SCR] / current[SCR]
    )

    next_visit["bun_mg_dl"] = (
        current["bun_mg_dl"]
        * creatinine_ratio ** 0.5
        * np.exp(rng.normal(0, 0.05, n))
    )

    # Other clinical measurements

    variation = {
        "bmi_kg_m2": 0.40,
        "serum_albumin_g_dl": 0.08,
        "potassium_mmol_l": 0.10,
        "sodium_mmol_l": 0.70,
        "uric_acid_mg_dl": 0.15
    }

    for feature, volatility in variation.items():

        next_visit[feature] = (
            mean_reverting_update(
                current[feature].to_numpy(),
                baseline[feature].to_numpy(),
                volatility
            )
        )

    # POC numerical safety boundaries.
    # These are not clinical reference ranges.

    bounds = {
        SCR: (0.10, 25),
        "urine_albumin_ug_ml": (0.01, 30000),
        "urine_creatinine_mg_dl": (1, 1000),
        "systolic_bp_mmhg": (50, 300),
        "diastolic_bp_mmhg": (25, 180),
        "hba1c_pct": (2, 20),
        "glucose_mg_dl": (20, 1000),
        "bun_mg_dl": (1, 250),
        "bmi_kg_m2": (10, 100),
        "serum_albumin_g_dl": (0.5, 7),
        "potassium_mmol_l": (1.5, 9),
        "sodium_mmol_l": (100, 180),
        "uric_acid_mg_dl": (0.2, 25)
    }

    for feature, (lower, upper) in bounds.items():

        next_visit[feature] = (
            next_visit[feature].clip(lower, upper)
        )

    # Maintain blood pressure consistency

    next_visit["diastolic_bp_mmhg"] = (
        np.minimum(
            next_visit["diastolic_bp_mmhg"],
            next_visit["systolic_bp_mmhg"] - 5
        )
    )

    # Recalculate derived clinical measurements

    next_visit = calculate_markers(next_visit)

    next_visit["visit_number"] = visit_number
    next_visit["month"] = month

    visits.append(next_visit.copy())

    current = next_visit.copy()

    print(
        f"Visit {visit_number}: "
        f"month={month}, records={len(current)}, "
        f"mean_eGFR={current[EGFR].mean():.2f}"
    )


# 10. Combine longitudinal records

longitudinal = pd.concat(
    visits,
    ignore_index=True
)

longitudinal = longitudinal.sort_values(
    ["patient_id", "month"]
).reset_index(drop=True)


# 11. Calculate changes from baseline

baseline_egfr = longitudinal.groupby(
    "patient_id"
)[EGFR].transform("first")

longitudinal["egfr_change_from_baseline"] = (
    longitudinal[EGFR] - baseline_egfr
)

longitudinal["egfr_decline_pct"] = (
    (baseline_egfr - longitudinal[EGFR])
    / baseline_egfr
    * 100
)


# 12. Create future outcome labels
# Future information is stored separately
# to avoid accidentally using it as input.

grouped = longitudinal.groupby(
    "patient_id"
)

labels = longitudinal[
    ["patient_id", "month"]
].copy()

labels["next_visit_egfr"] = (
    grouped[EGFR].shift(-1)
)

labels["next_visit_marker_abnormal"] = (
    grouped[TARGET].shift(-1)
).astype("Int64")

labels["egfr_12_months_ahead"] = (
    grouped[EGFR].shift(-2)
)

labels["marker_12_months_ahead"] = (
    grouped[TARGET].shift(-2)
).astype("Int64")

future_egfr = labels[
    "egfr_12_months_ahead"
]

labels["simulated_12m_decline_20pct"] = (
    pd.Series(
        pd.NA,
        index=labels.index,
        dtype="Int64"
    )
)

available = future_egfr.notna()

labels.loc[
    available,
    "simulated_12m_decline_20pct"
] = (
    future_egfr[available]
    <= longitudinal.loc[available, EGFR] * 0.80
).astype(int)


# 13. Patient-level summary

first = longitudinal[
    longitudinal["month"] == 0
].set_index("patient_id")

last = longitudinal[
    longitudinal["month"] == 24
].set_index("patient_id")

patient_summary = pd.DataFrame({
    "baseline_egfr": first[EGFR],
    "final_egfr": last[EGFR],
    "baseline_uacr": first[UACR],
    "final_uacr": last[UACR],
    "baseline_marker": first[TARGET],
    "final_marker": last[TARGET]
})

patient_summary["egfr_change_24m"] = (
    patient_summary["final_egfr"]
    - patient_summary["baseline_egfr"]
)

patient_summary["annualized_egfr_change"] = (
    patient_summary["egfr_change_24m"] / 2
)

patient_summary["simulated_new_abnormal_marker"] = (
    (patient_summary["baseline_marker"] == 0)
    & (patient_summary["final_marker"] == 1)
).astype(int)

patient_summary["simulated_egfr_decline_20pct"] = (
    patient_summary["final_egfr"]
    <= patient_summary["baseline_egfr"] * 0.80
).astype(int)

patient_summary = patient_summary.reset_index()


# 14. Visit-level statistical summary

visit_summary = longitudinal.groupby(
    "month"
).agg(
    records=("patient_id", "count"),
    mean_egfr=(EGFR, "mean"),
    median_egfr=(EGFR, "median"),
    mean_creatinine=(SCR, "mean"),
    median_uacr=(UACR, "median"),
    abnormal_marker_rate=(TARGET, "mean")
).reset_index()

visit_summary["abnormal_marker_percentage"] = (
    visit_summary["abnormal_marker_rate"] * 100
)


# 15. Longitudinal validation

visit_counts = longitudinal.groupby(
    "patient_id"
).size()

expected_target = (
    (longitudinal[EGFR] < 60)
    | (longitudinal[UACR] >= 30)
).astype(int)

actual_months = longitudinal.groupby(
    "patient_id"
)["month"].apply(tuple)

checks = {
    "expected_total_records": bool(
        len(longitudinal) == n * len(MONTHS)
    ),

    "expected_unique_patients": bool(
        longitudinal["patient_id"].nunique() == n
    ),

    "five_visits_per_patient": bool(
        (visit_counts == len(MONTHS)).all()
    ),

    "correct_visit_schedule": bool(
        actual_months.apply(
            lambda x: x == tuple(MONTHS)
        ).all()
    ),

    "unique_patient_month": bool(
        not longitudinal.duplicated(
            ["patient_id", "month"]
        ).any()
    ),

    "no_missing_measurements": bool(
        longitudinal.notna().all().all()
    ),

    "finite_numeric_values": bool(
        np.isfinite(
            longitudinal.select_dtypes(
                include=[np.number]
            ).to_numpy()
        ).all()
    ),

    "positive_creatinine": bool(
        (longitudinal[SCR] > 0).all()
    ),

    "positive_egfr": bool(
        (longitudinal[EGFR] > 0).all()
    ),

    "non_negative_uacr": bool(
        (longitudinal[UACR] >= 0).all()
    ),

    "valid_blood_pressure": bool(
        (
            longitudinal["systolic_bp_mmhg"]
            > longitudinal["diastolic_bp_mmhg"]
        ).all()
    ),

    "target_consistency": bool(
        (expected_target == longitudinal[TARGET]).all()
    ),

    "egfr_formula_consistency": bool(
        np.allclose(
            longitudinal[EGFR],
            calculate_egfr(longitudinal),
            atol=0.0001,
            rtol=0
        )
    ),

    "uacr_formula_consistency": bool(
        np.allclose(
            longitudinal[UACR],
            longitudinal["urine_albumin_ug_ml"]
            / longitudinal["urine_creatinine_mg_dl"]
            * 100,
            atol=0.0001,
            rtol=0
        )
    ),

    "fixed_sex_per_patient": bool(
        (
            longitudinal.groupby(
                "patient_id"
            )["sex"].nunique() == 1
        ).all()
    ),

    "fixed_diabetes_history": bool(
        (
            longitudinal.groupby(
                "patient_id"
            )["diabetes_history"].nunique() == 1
        ).all()
    ),

    "fixed_hypertension_history": bool(
        (
            longitudinal.groupby(
                "patient_id"
            )["hypertension_history"].nunique() == 1
        ).all()
    ),

    "next_visit_label_count": bool(
        labels["next_visit_egfr"].notna().sum()
        == n * 4
    ),

    "twelve_month_label_count": bool(
        labels["egfr_12_months_ahead"].notna().sum()
        == n * 3
    )
}

print("\nLONGITUDINAL VALIDATION")

for name, passed in checks.items():

    print(
        f"{name}: "
        f"{'PASS' if passed else 'FAIL'}"
    )

if not all(checks.values()):

    raise ValueError(
        "Longitudinal validation failed: "
        + str([
            key for key, value in checks.items()
            if not value
        ])
    )


# 16. Save datasets

DATASET_FILE = (
    OUTPUT / "synthetic_longitudinal.csv"
)

longitudinal.to_csv(
    DATASET_FILE,
    index=False
)

labels.to_csv(
    OUTPUT / "future_outcome_labels.csv",
    index=False
)

patient_summary.to_csv(
    OUTPUT / "patient_progression_summary.csv",
    index=False
)

visit_summary.to_csv(
    REPORTS / "07_visit_statistics.csv",
    index=False
)


# 17. Plot average eGFR trend

plt.figure(figsize=(9, 5))

plt.plot(
    visit_summary["month"],
    visit_summary["mean_egfr"],
    marker="o"
)

plt.title("Simulated Mean eGFR Over Time")
plt.xlabel("Follow-up Month")
plt.ylabel("Mean eGFR")
plt.grid(alpha=0.3)
plt.tight_layout()

plt.savefig(
    PLOTS / "01_mean_egfr_trend.png",
    dpi=200
)

plt.close()


# 18. Plot sample patient trajectories

sample_ids = baseline[
    "patient_id"
].sample(
    20,
    random_state=SEED
)

plt.figure(figsize=(11, 6))

for patient_id in sample_ids:

    patient = longitudinal[
        longitudinal["patient_id"] == patient_id
    ]

    plt.plot(
        patient["month"],
        patient[EGFR],
        marker="o",
        alpha=0.7
    )

plt.axhline(
    60,
    linestyle="--",
    label="eGFR screening threshold"
)

plt.title("20 Simulated Patient Trajectories")
plt.xlabel("Follow-up Month")
plt.ylabel("eGFR")
plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()

plt.savefig(
    PLOTS / "02_patient_trajectories.png",
    dpi=200
)

plt.close()


# 19. Plot abnormal marker trend

plt.figure(figsize=(9, 5))

plt.plot(
    visit_summary["month"],
    visit_summary["abnormal_marker_percentage"],
    marker="o"
)

plt.title("Simulated Abnormal Marker Percentage")
plt.xlabel("Follow-up Month")
plt.ylabel("Percentage")
plt.grid(alpha=0.3)
plt.tight_layout()

plt.savefig(
    PLOTS / "03_abnormal_marker_trend.png",
    dpi=200
)

plt.close()


# 20. Plot annualized eGFR change

plt.figure(figsize=(9, 5))

plt.hist(
    patient_summary["annualized_egfr_change"],
    bins=50
)

plt.title("Simulated Annualized eGFR Change")
plt.xlabel("eGFR Change per Year")
plt.ylabel("Patient Count")
plt.tight_layout()

plt.savefig(
    PLOTS / "04_annualized_egfr_change.png",
    dpi=200
)

plt.close()


# 21. Generate simulation report

report = {
    "simulation_method": "Monte Carlo",

    "simulation_type":
        "Assumption-based longitudinal POC",

    "random_seed": SEED,

    "unique_patients": n,

    "visits_per_patient": len(MONTHS),

    "visit_months": MONTHS,

    "followup_duration_months": 24,

    "total_longitudinal_records": len(longitudinal),

    "total_columns": len(longitudinal.columns),

    "baseline_mean_egfr": float(
        first[EGFR].mean()
    ),

    "final_mean_egfr": float(
        last[EGFR].mean()
    ),

    "mean_annualized_egfr_change": float(
        patient_summary[
            "annualized_egfr_change"
        ].mean()
    ),

    "baseline_abnormal_percentage": float(
        first[TARGET].mean() * 100
    ),

    "final_abnormal_percentage": float(
        last[TARGET].mean() * 100
    ),

    "simulated_new_abnormal_marker_patients": int(
        patient_summary[
            "simulated_new_abnormal_marker"
        ].sum()
    ),

    "simulated_20pct_decline_patients": int(
        patient_summary[
            "simulated_egfr_decline_20pct"
        ].sum()
    ),

    "next_visit_labels": int(
        labels["next_visit_egfr"].notna().sum()
    ),

    "twelve_month_labels": int(
        labels["egfr_12_months_ahead"].notna().sum()
    ),

    "simulation_parameters": PARAMETERS,

    "numerical_safety_bounds": bounds,

    "validation_checks": checks,

    "baseline_sha256": hashlib.sha256(
        INPUT.read_bytes()
    ).hexdigest(),

    "real_longitudinal_data_used": False,

    "cric_calibration_completed": False,

    "clinical_validation_completed": False,

    "privacy_guarantee": False,

    "status": "simulated"
}

with open(
    REPORTS / "07_simulation_report.json",
    "w"
) as file:

    json.dump(report, file, indent=4)


# 22. Final output

print("\n" + "=" * 60)
print("PHASE 7 - FINAL RESULTS")
print("=" * 60)

print(json.dumps(report, indent=4))

print("\nVISIT STATISTICS")

print(
    visit_summary.round(3).to_string(index=False)
)

print("\nFIRST PATIENT TRAJECTORY")

first_id = baseline["patient_id"].iloc[0]

print(
    longitudinal.loc[
        longitudinal["patient_id"] == first_id,
        [
            "patient_id",
            "month",
            "age_years",
            SCR,
            EGFR,
            UACR,
            TARGET
        ]
    ].to_string(index=False)
)

print("\nLongitudinal shape:", longitudinal.shape)

print("\nPHASE 7 - SIMULATION COMPLETED")

print("Datasets saved in:", OUTPUT)
print("Reports saved in:", REPORTS)
print("Plots saved in:", PLOTS)