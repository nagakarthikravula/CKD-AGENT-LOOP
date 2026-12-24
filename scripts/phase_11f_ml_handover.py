import json
import sys
import shutil
import hashlib
import tempfile
import zipfile

from pathlib import Path
from datetime import datetime, timezone

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

from timeline.leakage_validator import LeakageValidator


SOURCE = ROOT / "outputs/phase_11"
DIST = ROOT / "dist"

TARGET = "simulated_decline_5pct_12m"

KEYS = [
    "landmark_id",
    "patient_id",
    "prediction_month",
    "split",
]

TARGETS = [
    "simulated_decline_5pct_12m",
    "simulated_decline_10pct_12m",
    "simulated_decline_15pct_12m",
    "simulated_decline_20pct_12m",
    "future_egfr_change_12m",
]

PREDICTORS = sorted(LeakageValidator.PREDICTORS)


def write_json(path, data):

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with open(path, "w", encoding="utf-8") as file:

        json.dump(data, file, indent=4)


def create_zip(folder, output_path):

    with zipfile.ZipFile(
        output_path,
        "w",
        compression=zipfile.ZIP_DEFLATED,
    ) as archive:

        for path in sorted(folder.rglob("*")):

            if path.is_file():

                archive.write(
                    path,
                    path.relative_to(folder),
                )

    with zipfile.ZipFile(output_path) as archive:

        if archive.testzip() is not None:

            raise RuntimeError("ZIP integrity check failed.")

    sha256 = hashlib.sha256()

    with open(output_path, "rb") as file:

        for chunk in iter(
            lambda: file.read(1024 * 1024), b""
        ):

            sha256.update(chunk)

    print("\nPACKAGE:", output_path.name)

    print(
        "SIZE MB:",
        round(output_path.stat().st_size / 1024**2, 2)
    )

    print("SHA256:", sha256.hexdigest())

    print("ZIP integrity: PASS")


def main():

    print("=" * 65)
    print("PHASE 11F - ML HANDOVER V2")
    print("=" * 65)

    features = pd.read_csv(
        SOURCE / "landmark_features.csv"
    )

    labels = pd.read_csv(
        SOURCE / "landmark_labels.csv"
    )

    manifest = pd.read_csv(
        ROOT / "outputs/phase_09/"
        "synthetic_patient_split_manifest.csv"
    )

    with open(
        SOURCE / "leakage_summary.json",
        encoding="utf-8",
    ) as file:

        validation_summary = json.load(file)

    if validation_summary["status"] != "PASS":

        raise RuntimeError(
            "Leakage validation has not passed."
        )

    validator = LeakageValidator(
        features,
        labels,
        manifest,
    )

    if not all([
        validator.check_feature_allowlist(),
        validator.check_unique_landmarks(),
        validator.check_feature_label_alignment(),
        validator.check_patient_splits(),
        validator.check_observation_cutoff(),
        validator.check_availability_cutoff(),
    ]):

        raise RuntimeError("Pre-packaging checks failed.")

    # Join features and labels using explicit keys.
    dataset = features[
        KEYS + PREDICTORS
    ].merge(
        labels[KEYS + TARGETS],
        on=KEYS,
        how="inner",
        validate="one_to_one",
    )

    if len(dataset) != len(features):

        raise ValueError("Feature-label join mismatch.")

    train = dataset[
        dataset["split"] == "train"
    ].copy()

    validation = dataset[
        dataset["split"] == "validation"
    ].copy()

    test = dataset[
        dataset["split"] == "test"
    ].copy()

    train_ids = set(train["patient_id"])
    validation_ids = set(validation["patient_id"])
    test_ids = set(test["patient_id"])

    if (
        train_ids & validation_ids
        or train_ids & test_ids
        or validation_ids & test_ids
    ):

        raise ValueError("Patient overlap detected.")

    expected_counts = (21000, 4500, 4500)

    actual_counts = (
        len(train),
        len(validation),
        len(test),
    )

    if actual_counts != expected_counts:

        raise ValueError(
            f"Unexpected split counts: {actual_counts}"
        )

    if dataset[TARGETS].isna().any().any():

        raise ValueError("Missing eligible targets.")

    print("\nDataset counts")

    print("Train:", len(train))
    print("Validation:", len(validation))
    print("Test:", len(test))

    print("Predictors:", len(PREDICTORS))

    DIST.mkdir(
        parents=True,
        exist_ok=True,
    )

    with tempfile.TemporaryDirectory() as temp:

        temp = Path(temp)

        ml = temp / "ML"
        judge = temp / "Judge"

        for folder in [ml, judge]:

            for name in [
                "datasets",
                "schema",
                "reports",
            ]:

                (folder / name).mkdir(
                    parents=True,
                    exist_ok=True,
                )

        # Primary target only in primary datasets.
        primary_columns = (
            KEYS + PREDICTORS + [TARGET]
        )

        train[primary_columns].to_csv(
            ml / "datasets/train.csv",
            index=False,
        )

        validation[primary_columns].to_csv(
            ml / "datasets/validation.csv",
            index=False,
        )

        test[primary_columns].to_csv(
            judge / "datasets/test.csv",
            index=False,
        )

        # Separate optional experimental targets.
        train[KEYS + TARGETS].to_csv(
            ml / "datasets/train_optional_targets.csv",
            index=False,
        )

        validation[KEYS + TARGETS].to_csv(
            ml / "datasets/validation_optional_targets.csv",
            index=False,
        )

        test[KEYS + TARGETS].to_csv(
            judge / "datasets/test_optional_targets.csv",
            index=False,
        )

        feature_schema = {
            "version": "2.0",
            "feature_count": len(PREDICTORS),
            "predictor_columns": PREDICTORS,
            "categorical_columns": ["sex"],
            "numeric_columns": [
                col for col in PREDICTORS
                if col != "sex"
            ],
            "metadata_columns": KEYS,
            "excluded_from_model": KEYS + TARGETS,
            "missing_history_policy": (
                "Fit imputation using training data only."
            ),
        }

        target_schema = {
            "primary_target": TARGET,
            "task": "binary_classification",
            "prediction_horizon_months": 12,
            "positive_class": 1,
            "negative_class": 0,
            "definition": (
                "Simulated eGFR decline of at least 5 percent "
                "at exactly 12 months."
            ),
            "optional_targets": TARGETS,
            "clinical_validation": False,
        }

        dictionary = pd.DataFrame([
            {
                "column": col,
                "role": "predictor",
                "dtype": str(train[col].dtype),
                "train_missing_count": int(
                    train[col].isna().sum()
                ),
            }
            for col in PREDICTORS
        ])

        for folder in [ml, judge]:

            write_json(
                folder / "schema/feature_schema.json",
                feature_schema,
            )

            write_json(
                folder / "schema/target_schema.json",
                target_schema,
            )

            dictionary.to_csv(
                folder / "schema/feature_dictionary.csv",
                index=False,
            )

        # Development-only statistics.
        development_summary = {
            "created_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "training_rows": len(train),
            "validation_rows": len(validation),
            "training_patients": len(train_ids),
            "validation_patients": len(validation_ids),
            "training_positive_count": int(
                train[TARGET].sum()
            ),
            "validation_positive_count": int(
                validation[TARGET].sum()
            ),
            "training_positive_rate": float(
                train[TARGET].mean()
            ),
            "validation_positive_rate": float(
                validation[TARGET].mean()
            ),
        }

        write_json(
            ml / "reports/dataset_summary.json",
            development_summary,
        )

        # Complete audit evidence goes to Judge.
        report_files = [
            "timeline_summary.json",
            "landmark_summary.json",
            "leakage_validation_report.csv",
            "truncation_replay_report.csv",
            "red_team_report.csv",
            "leakage_summary.json",
            "pytest_report.xml",
        ]

        for name in report_files:

            source = SOURCE / name

            if not source.exists():

                raise FileNotFoundError(source)

            shutil.copy2(
                source,
                judge / "reports" / name,
            )

        manifest.to_csv(
            judge / "datasets/patient_split_manifest.csv",
            index=False,
        )

        # Share aggregate validation results with ML.
        shutil.copy2(
            SOURCE / "leakage_summary.json",
            ml / "reports/leakage_summary.json",
        )

        ml_readme = """
# CKD ML Handover V2

Synthetic research POC dataset.

## Primary experiment

Predict simulated 5% or greater eGFR decline
within the next 12 months.

## Dataset usage

- train.csv: training only
- validation.csv: tuning and model selection
- Locked test data is not included.

## ML requirements

1. Use only predictor_columns from feature_schema.json.
2. Do not train on patient IDs or landmark IDs.
3. Do not use optional targets as input features.
4. Fit preprocessing on training data only.
5. Handle missing historical features using
   training-fitted imputation.
6. Use patient-grouped cross-validation.
7. Compare Dummy, Logistic Regression,
   Random Forest and gradient boosting models.
8. Report AUROC, AUPRC, precision, recall,
   F1, Brier score and calibration.
9. Track experiments using MLflow.
10. Save preprocessing and model together.

Do not claim clinical validity.
"""

        judge_readme = """
# CKD Independent Judge Handover V2

RESTRICTED EVALUATION PACKAGE.

The test dataset must not be used for training,
feature selection, threshold tuning or calibration.

Evaluate frozen candidate models using the
approved feature schema.

The supplied data validation reports are not
equivalent to independent model approval.

Keep test outcomes private from ML development.
"""

        limitations = """
# Limitations

- All patient records are synthetic.
- Longitudinal progression is assumption-based.
- Availability month is simulated.
- The primary target is provisional.
- A 5% decline is not confirmed CKD progression.
- Existing splits are patient-disjoint,
  not strictly chronological.
- Follow-up ends at month 24.
- No clinical deployment is supported.
- Sampled truncation replay does not prove
  absence of every possible leakage mechanism.
"""

        (ml / "README.md").write_text(
            ml_readme.strip(),
            encoding="utf-8",
        )

        (judge / "README.md").write_text(
            judge_readme.strip(),
            encoding="utf-8",
        )

        for folder in [ml, judge]:

            (folder / "LIMITATIONS.md").write_text(
                limitations.strip(),
                encoding="utf-8",
            )

        create_zip(
            ml,
            DIST / "CKD_ML_Handover_V2.zip",
        )

        create_zip(
            judge,
            DIST / "CKD_Judge_Handover_V2.zip",
        )

    print("\nPHASE 11F COMPLETED")


if __name__ == "__main__":
    main()