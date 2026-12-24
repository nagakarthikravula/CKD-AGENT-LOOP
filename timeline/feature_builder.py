import numpy as np
import pandas as pd


class HistoricalFeatureBuilder:

    EGFR = "egfr_ml_min_1_73m2"
    UACR = "uacr_mg_g"

    LATEST_COLUMNS = [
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
    ]

    def __init__(self, timeline_builder):

        self.timeline_builder = timeline_builder

    @staticmethod
    def calculate_slope(months, values):

        months = np.asarray(months, dtype=float)
        values = np.asarray(values, dtype=float)

        if len(values) < 2:
            return np.nan

        if len(np.unique(months)) < 2:
            return np.nan

        slope = np.polyfit(months, values, 1)[0]

        # Convert monthly slope to annual slope.
        return float(slope * 12)

    @staticmethod
    def historical_change(snapshot, column, months_back):

        latest = snapshot.iloc[-1]

        target_month = (
            latest["observation_month"] - months_back
        )

        historical = snapshot[
            snapshot["observation_month"] == target_month
        ]

        if historical.empty:
            return np.nan

        previous = historical.iloc[-1]

        return float(
            latest[column] - previous[column]
        )

    def build_features(self, patient_id, as_of_month):

        snapshot = self.timeline_builder.snapshot(
            patient_id=patient_id,
            as_of_month=as_of_month,
        )

        if snapshot.empty:
            raise ValueError(
                f"No available history for {patient_id}"
            )

        snapshot = snapshot.sort_values(
            "observation_month"
        ).reset_index(drop=True)

        latest = snapshot.iloc[-1]

        egfr = snapshot[self.EGFR]
        uacr = snapshot[self.UACR]
        months = snapshot["observation_month"]

        features = {
            "patient_id": patient_id,
            "prediction_month": as_of_month,
            "split": latest["split"],
        }

        # Latest clinical measurements.
        for column in self.LATEST_COLUMNS:
            features[column] = latest[column]

        # Kidney function features.
        features.update({

            "latest_egfr": float(egfr.iloc[-1]),

            "egfr_mean": float(egfr.mean()),

            "egfr_min": float(egfr.min()),

            "egfr_max": float(egfr.max()),

            "egfr_std": (
                float(egfr.std(ddof=0))
                if len(egfr) >= 2
                else np.nan
            ),

            "egfr_slope_per_year":
                self.calculate_slope(months, egfr),

            "egfr_change_6m":
                self.historical_change(
                    snapshot, self.EGFR, 6
                ),

            "egfr_change_12m":
                self.historical_change(
                    snapshot, self.EGFR, 12
                ),

            "latest_uacr": float(uacr.iloc[-1]),

            "uacr_mean": float(uacr.mean()),

            "uacr_max": float(uacr.max()),

            "uacr_slope_per_year":
                self.calculate_slope(months, uacr),

            "mean_systolic_bp": float(
                snapshot["systolic_bp_mmhg"].mean()
            ),

            "mean_diastolic_bp": float(
                snapshot["diastolic_bp_mmhg"].mean()
            ),

            "mean_hba1c": float(
                snapshot["hba1c_pct"].mean()
            ),

            "mean_glucose": float(
                snapshot["glucose_mg_dl"].mean()
            ),

            "visit_count": int(len(snapshot)),

            "history_duration_months": float(
                months.max() - months.min()
            ),

            "months_since_last_visit": float(
                as_of_month - months.max()
            ),

            # Audit metadata.
            "max_observation_month": float(
                months.max()
            ),

            "max_availability_month": float(
                snapshot["availability_month"].max()
            ),

            "availability_assumed": bool(
                snapshot["availability_assumed"].any()
            ),
        })

        # Temporal safety checks.
        if features["max_observation_month"] > as_of_month:
            raise ValueError("Observation leakage detected.")

        if features["max_availability_month"] > as_of_month:
            raise ValueError("Availability leakage detected.")

        return features