import numpy as np
import pandas as pd


class LeakageValidator:

    METADATA = {
        "landmark_id",
        "patient_id",
        "prediction_month",
        "split",
        "max_observation_month",
        "max_availability_month",
        "availability_assumed",
    }

    PREDICTORS = {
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
        "diabetes_history",
        "kidney_marker_abnormal",
        "latest_egfr",
        "egfr_mean",
        "egfr_min",
        "egfr_max",
        "egfr_std",
        "egfr_slope_per_year",
        "egfr_change_6m",
        "egfr_change_12m",
        "latest_uacr",
        "uacr_mean",
        "uacr_max",
        "uacr_slope_per_year",
        "mean_systolic_bp",
        "mean_diastolic_bp",
        "mean_hba1c",
        "mean_glucose",
        "visit_count",
        "history_duration_months",
        "months_since_last_visit",
    }

    KEYS = [
        "landmark_id",
        "patient_id",
        "prediction_month",
        "split",
    ]

    def __init__(self, features, labels, manifest):

        self.features = features.copy()
        self.labels = labels.copy()
        self.manifest = manifest.copy()

        self.results = []

    def record(self, name, passed, details=""):

        result = {
            "check": name,
            "status": "PASS" if passed else "FAIL",
            "details": details,
        }

        self.results.append(result)

        print(f"{name}: {result['status']}")

        return passed

    def check_feature_allowlist(self):

        expected = self.PREDICTORS | self.METADATA

        actual = set(self.features.columns)

        unexpected = actual - expected
        missing = expected - actual

        return self.record(
            "Feature allowlist",
            not unexpected and not missing,
            f"Unexpected: {sorted(unexpected)}; "
            f"Missing: {sorted(missing)}",
        )

    def check_observation_cutoff(self):

        passed = (
            self.features["max_observation_month"]
            <= self.features["prediction_month"]
        ).all()

        return self.record(
            "Observation cutoff",
            bool(passed),
        )

    def check_availability_cutoff(self):

        passed = (
            self.features["max_availability_month"]
            <= self.features["prediction_month"]
        ).all()

        return self.record(
            "Availability cutoff",
            bool(passed),
        )

    def check_unique_landmarks(self):

        passed = (
            not self.features["landmark_id"].duplicated().any()
            and not self.labels["landmark_id"].duplicated().any()
            and not self.features.duplicated(
                ["patient_id", "prediction_month"]
            ).any()
        )

        return self.record(
            "Unique landmarks",
            passed,
        )

    def check_feature_label_alignment(self):

        left = self.features[self.KEYS].sort_values(
            "landmark_id"
        ).reset_index(drop=True)

        right = self.labels[self.KEYS].sort_values(
            "landmark_id"
        ).reset_index(drop=True)

        passed = (
            not left.empty
            and not left.isna().any().any()
            and not right.isna().any().any()
            and left.equals(right)
        )

        return self.record(
            "Feature-label alignment",
            passed,
        )

    def check_patient_splits(self):

        manifest = self.manifest

        if (
            manifest["patient_id"].duplicated().any()
            or manifest[["patient_id", "split"]]
            .isna().any().any()
            or not manifest["split"].isin(
                ["train", "validation", "test"]
            ).all()
        ):
            return self.record(
                "Patient split integrity", False
            )

        merged = self.features.merge(
            manifest,
            on="patient_id",
            how="left",
            suffixes=("", "_expected"),
            validate="many_to_one",
        )

        passed = (
            merged["split_expected"].notna().all()
            and (
                merged["split"] == merged["split_expected"]
            ).all()
            and (
                self.features.groupby("patient_id")
                ["split"].nunique() == 1
            ).all()
        )

        return self.record(
            "Patient split integrity",
            bool(passed),
        )

    def check_prediction_horizon(self):

        passed = (
            (
                self.labels["outcome_month"]
                - self.labels["prediction_month"]
            ) == 12
        ).all()

        return self.record(
            "Prediction horizon",
            bool(passed),
        )

    def check_label_availability(self):

        passed = (
            self.labels["label_available_month"]
            >= self.labels["outcome_month"]
        ).all()

        return self.record(
            "Label availability",
            bool(passed),
        )

    def check_label_integrity(self, timeline):

        source = timeline[
            [
                "patient_id",
                "observation_month",
                "availability_month",
                "egfr_ml_min_1_73m2",
            ]
        ].copy()

        current = source.rename(columns={
            "observation_month": "prediction_month",
            "availability_month": "current_available",
            "egfr_ml_min_1_73m2": "current_egfr",
        })

        future = source.rename(columns={
            "observation_month": "outcome_month",
            "availability_month": "future_available",
            "egfr_ml_min_1_73m2": "actual_future_egfr",
        })

        df = self.labels.merge(
            current,
            on=["patient_id", "prediction_month"],
            how="left",
            validate="many_to_one",
        ).merge(
            future,
            on=["patient_id", "outcome_month"],
            how="left",
            validate="many_to_one",
        )

        expected_decline = (
            (df["current_egfr"] - df["actual_future_egfr"])
            / df["current_egfr"]
        ) * 100

        expected_change = (
            df["actual_future_egfr"] - df["current_egfr"]
        )

        passed = (
            (df["current_egfr"] > 0).all()
            and (df["actual_future_egfr"] > 0).all()
            and (
                df["current_available"]
                <= df["prediction_month"]
            ).all()
            and np.allclose(
                df["future_available"],
                df["label_available_month"],
            )
            and np.allclose(
                df["future_egfr_12m"],
                df["actual_future_egfr"],
            )
            and np.allclose(
                df["future_egfr_change_12m"],
                expected_change,
            )
            and np.allclose(
                df["future_egfr_decline_pct_12m"],
                expected_decline,
            )
        )

        for threshold in [5, 10, 15, 20]:

            column = (
                f"simulated_decline_{threshold}pct_12m"
            )

            expected = (
                expected_decline >= threshold
            ).astype(int)

            passed = passed and (
                df[column] == expected
            ).all()

        return self.record(
            "Label integrity",
            bool(passed),
        )

    def run_all(self, timeline):

        self.results = []

        self.check_feature_allowlist()
        self.check_unique_landmarks()
        self.check_observation_cutoff()
        self.check_availability_cutoff()
        self.check_feature_label_alignment()
        self.check_patient_splits()
        self.check_prediction_horizon()
        self.check_label_availability()
        self.check_label_integrity(timeline)

        return pd.DataFrame(self.results)