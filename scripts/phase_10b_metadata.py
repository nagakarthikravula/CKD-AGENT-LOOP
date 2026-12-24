from pathlib import Path
import pandas as pd
import numpy as np
import json
import hashlib

# 1. Project paths

ROOT = Path(__file__).resolve().parents[1]

DOCS = ROOT / "docs"
OUTPUT = ROOT / "outputs"
REPORTS = ROOT / "reports"

DOCS.mkdir(parents=True, exist_ok=True)

print("=" * 60)
print("PHASE 10B - DATA DICTIONARY AND METADATA")
print("=" * 60)


# 2. Clinical feature definitions

DEFINITIONS = {

    "participant_id": (
        "Original NHANES participant identifier",
        "Identifier",
        "NHANES",
        "Identifier"
    ),

    "patient_id": (
        "Patient identifier within the dataset",
        "Identifier",
        "Pipeline assigned",
        "Identifier"
    ),

    "age_years": (
        "Age of participant or simulated patient",
        "years",
        "NHANES / Simulation",
        "Demographic"
    ),

    "sex": (
        "Recorded sex: male or female",
        "Category",
        "NHANES / Gaussian Copula",
        "Demographic"
    ),

    "serum_creatinine_mg_dl": (
        "Serum creatinine concentration",
        "mg/dL",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "bun_mg_dl": (
        "Blood urea nitrogen concentration",
        "mg/dL",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "serum_albumin_g_dl": (
        "Serum albumin concentration",
        "g/dL",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "urine_albumin_ug_ml": (
        "Urinary albumin concentration",
        "ug/mL",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "urine_creatinine_mg_dl": (
        "Urinary creatinine concentration",
        "mg/dL",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "uacr_mg_g": (
        "Urine albumin-to-creatinine ratio",
        "mg/g",
        "Reported NHANES / Derived synthetic",
        "Kidney marker"
    ),

    "egfr_ml_min_1_73m2": (
        "Estimated glomerular filtration rate "
        "using CKD-EPI 2021 creatinine equation",
        "mL/min/1.73m2",
        "Derived",
        "Kidney marker"
    ),

    "bmi_kg_m2": (
        "Body mass index",
        "kg/m2",
        "Examination / Simulation",
        "Clinical measurement"
    ),

    "hba1c_pct": (
        "Glycated hemoglobin",
        "%",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "glucose_mg_dl": (
        "Serum glucose concentration",
        "mg/dL",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "potassium_mmol_l": (
        "Serum potassium concentration",
        "mmol/L",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "sodium_mmol_l": (
        "Serum sodium concentration",
        "mmol/L",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "uric_acid_mg_dl": (
        "Serum uric acid concentration",
        "mg/dL",
        "Laboratory / Simulation",
        "Clinical measurement"
    ),

    "systolic_bp_mmhg": (
        "Systolic blood pressure",
        "mmHg",
        "Examination / Simulation",
        "Clinical measurement"
    ),

    "diastolic_bp_mmhg": (
        "Diastolic blood pressure",
        "mmHg",
        "Examination / Simulation",
        "Clinical measurement"
    ),

    "hypertension_history": (
        "Hypertension history: 0=no, 1=yes",
        "Binary",
        "Questionnaire / Simulation",
        "Risk factor"
    ),

    "diabetes_history": (
        "Diabetes history: 0=no, 1=yes",
        "Binary",
        "Questionnaire / Simulation",
        "Risk factor"
    ),

    "pregnancy_status": (
        "Original pregnancy status code; "
        "may be structurally missing",
        "Category",
        "NHANES",
        "Metadata"
    ),

    "kidney_marker_abnormal": (
        "1 if eGFR < 60 or UACR >= 30; "
        "otherwise 0. Not confirmed CKD diagnosis.",
        "Binary",
        "Derived",
        "Screening target"
    ),

    "data_source": (
        "Dataset provenance",
        "Category",
        "Pipeline",
        "Metadata"
    ),

    "month": (
        "Months elapsed since simulated baseline",
        "months",
        "Monte Carlo",
        "Temporal"
    ),

    "egfr_change_from_baseline": (
        "Current eGFR minus baseline eGFR",
        "mL/min/1.73m2",
        "Derived",
        "Historical feature"
    ),

    "egfr_decline_pct": (
        "Percentage eGFR decline from baseline",
        "%",
        "Derived",
        "Historical feature"
    ),

    "next_visit_egfr": (
        "Simulated eGFR six months ahead",
        "mL/min/1.73m2",
        "Future simulation",
        "Regression target"
    ),

    "egfr_12_months_ahead": (
        "Simulated eGFR twelve months ahead",
        "mL/min/1.73m2",
        "Future simulation",
        "Regression target"
    ),

    "next_visit_marker_abnormal": (
        "Simulated abnormal kidney marker "
        "status six months ahead",
        "Binary",
        "Future simulation",
        "Classification target"
    ),

    "marker_12_months_ahead": (
        "Simulated abnormal kidney marker "
        "status twelve months ahead",
        "Binary",
        "Future simulation",
        "Classification target"
    ),

    "simulated_12m_decline_20pct": (
        "At least 20% simulated eGFR decline "
        "over twelve months",
        "Binary",
        "Future simulation",
        "Classification target"
    ),

    "future_egfr_change_12m": (
        "Future twelve-month eGFR minus current eGFR",
        "mL/min/1.73m2",
        "Future simulation",
        "Regression target"
    ),

    "simulated_decline_20pct_24m": (
        "At least 20% simulated eGFR decline "
        "over twenty-four months",
        "Binary",
        "Future simulation",
        "Classification target"
    )
}
# Additional metadata definitions

DEFINITIONS.update({

    "is_synthetic": (
        "Indicator identifying synthetic data records",
        "Indicator",
        "Pipeline assigned",
        "Provenance metadata"
    ),

    "simulation_type": (
        "Identifier describing the simulation type "
        "used to generate the record",
        "Category",
        "Simulation pipeline",
        "Provenance metadata"
    ),

    "visit_number": (
        "Sequential visit index within a "
        "simulated patient trajectory",
        "Visit index",
        "Monte Carlo simulation",
        "Temporal metadata"
    )

})

# 3. Alternative experimental targets

for threshold in [5, 10, 15, 20]:

    name = f"simulated_decline_{threshold}pct_12m"

    DEFINITIONS[name] = (
        f"At least {threshold}% simulated "
        "eGFR decline over twelve months",
        "Binary",
        "Future simulation",
        "Experimental classification target"
    )


# 4. Core datasets

DATASETS = {

    "real_training":
        OUTPUT / "phase_03" / "real_train.csv",

    "synthetic_baseline":
        OUTPUT / "phase_06" / "synthetic_baseline.csv",

    "synthetic_longitudinal":
        OUTPUT / "phase_07" / "synthetic_longitudinal.csv",

    "future_outcome_labels":
        OUTPUT / "phase_07" / "future_outcome_labels.csv"
}


# 5. Include ML training datasets

for phase in ["phase_09", "phase_09b"]:

    for folder in sorted((OUTPUT / phase).iterdir()):

        if folder.is_dir():

            path = folder / "train.csv"

            if path.is_file():

                name = f"{phase}_{folder.name}"

                DATASETS[name] = path


# 6. Generate column-level metadata

dictionary_rows = []

dataset_rows = []

undocumented = set()

for name, path in DATASETS.items():

    df = pd.read_csv(path)

    print(
        f"Processing {name}: "
        f"{len(df)} rows, {len(df.columns)} columns"
    )

    dataset_rows.append({

        "dataset": name,

        "path": str(path.relative_to(ROOT)),

        "records": len(df),

        "columns": len(df.columns),

        "missing_cells":
            int(df.isna().sum().sum()),

        "size_bytes": path.stat().st_size,

        "sha256": hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
    })

    for column in df.columns:

        series = df[column]

        if column in DEFINITIONS:

            description, unit, source, role = (
                DEFINITIONS[column]
            )

        else:

            description = "Manual definition required"
            unit = "Unspecified"
            source = "Unspecified"
            role = "Review required"

            undocumented.add(column)

        numeric = pd.api.types.is_numeric_dtype(
            series
        )

        dictionary_rows.append({

            "dataset": name,

            "column": column,

            "description": description,

            "unit": unit,

            "source": source,

            "semantic_role": role,

            "data_type": str(series.dtype),

            "missing_count":
                int(series.isna().sum()),

            "missing_percentage":
                round(series.isna().mean() * 100, 4),

            "unique_values":
                int(series.nunique()),

            "observed_min":
                series.min() if numeric else None,

            "observed_max":
                series.max() if numeric else None
        })


# 7. Save detailed data dictionary

dictionary = pd.DataFrame(dictionary_rows)

dictionary.to_csv(
    DOCS / "DATA_DICTIONARY.csv",
    index=False
)


# 8. Save dataset catalog

catalog = pd.DataFrame(dataset_rows)

catalog.to_csv(
    DOCS / "DATASET_CATALOG.csv",
    index=False
)


# 9. Save feature glossary

glossary = pd.DataFrame([

    {
        "column": name,
        "description": definition[0],
        "unit": definition[1],
        "source": definition[2],
        "semantic_role": definition[3]
    }

    for name, definition in DEFINITIONS.items()
])

glossary.to_csv(
    DOCS / "FEATURE_GLOSSARY.csv",
    index=False
)


# 10. Final metadata report

report = {

    "datasets_documented": len(DATASETS),

    "dictionary_entries": len(dictionary),

    "feature_definitions": len(DEFINITIONS),

    "unique_columns_documented":
        int(dictionary["column"].nunique()),

    "undocumented_columns":
        sorted(undocumented),

    "undocumented_column_count":
        len(undocumented),

    "dataset_catalog_created": True,

    "sha256_tracking_enabled": True,

    "validation_test_statistics_used": False,

    "clinical_codebook_verified": False,

    "status": (
        "METADATA_COMPLETED"
        if not undocumented
        else "METADATA_REVIEW_REQUIRED"
    )
}

with open(
    REPORTS / "10b_metadata_report.json",
    "w"
) as file:

    json.dump(report, file, indent=4)


# 11. Final output

print("\n" + "=" * 60)
print("PHASE 10B - FINAL RESULTS")
print("=" * 60)

print(json.dumps(report, indent=4))

print("\nGenerated files:")

print(DOCS / "DATA_DICTIONARY.csv")
print(DOCS / "DATASET_CATALOG.csv")
print(DOCS / "FEATURE_GLOSSARY.csv")

print("\nPHASE 10B - METADATA GENERATION FINISHED")