from pathlib import Path

import numpy as np
import pandas as pd


class TimelineBuilder:

    PATIENT = "patient_id"
    TIME = "month"
    EGFR = "egfr_ml_min_1_73m2"

    # Explicit allowlist: future outcomes and unreviewed
    # derived columns are not included.
    ALLOWED_COLUMNS = [
        "patient_id",
        "month",
        "visit_number",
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
        "egfr_ml_min_1_73m2",
        "uacr_mg_g",
        "kidney_marker_abnormal",
        "data_source",
        "is_synthetic",
        "simulation_type",
    ]

    def __init__(
        self,
        longitudinal_path,
        split_manifest_path,
        assume_same_month_availability=False,
    ):

        self.longitudinal_path = Path(longitudinal_path)
        self.split_manifest_path = Path(split_manifest_path)

        self.assume_same_month_availability = (
            assume_same_month_availability
        )

        self.timeline = None

    def build(self):

        visits = pd.read_csv(self.longitudinal_path)
        splits = pd.read_csv(self.split_manifest_path)

        self.validate_inputs(visits, splits)

        # Keep only reviewed source columns.
        timeline = visits[self.ALLOWED_COLUMNS].copy()

        timeline["observation_month"] = timeline["month"]

        # Availability must be explicit or assumed
        # with documented POC limitations.
        if "availability_month" in visits.columns:

            timeline["availability_month"] = pd.to_numeric(
                visits["availability_month"],
                errors="raise",
            )

            timeline["availability_assumed"] = False

        elif self.assume_same_month_availability:

            timeline["availability_month"] = timeline["month"]
            timeline["availability_assumed"] = True

        else:

            raise ValueError(
                "Availability timestamps missing. "
                "Explicit POC assumption required."
            )

        availability = timeline["availability_month"]

        if (
            not np.isfinite(availability).all()
            or (availability < timeline["observation_month"]).any()
        ):
            raise ValueError("Invalid availability time.")

        timeline = timeline.merge(
            splits[["patient_id", "split"]],
            on="patient_id",
            how="left",
            validate="many_to_one",
        )

        if timeline["split"].isna().any():
            raise ValueError("Missing patient split assignment.")

        timeline = timeline.sort_values(
            ["patient_id", "observation_month"]
        ).reset_index(drop=True)

        self.timeline = timeline

        return timeline

    def validate_inputs(self, visits, splits):

        missing = set(self.ALLOWED_COLUMNS) - set(visits.columns)

        if missing:
            raise ValueError(
                f"Missing longitudinal columns: {missing}"
            )

        if not {"patient_id", "split"}.issubset(splits.columns):
            raise ValueError("Invalid split manifest.")

        if visits[self.ALLOWED_COLUMNS].isna().any().any():
            raise ValueError("Missing source values.")

        if splits[["patient_id", "split"]].isna().any().any():
            raise ValueError("Missing split manifest values.")

        if visits.duplicated(["patient_id", "month"]).any():
            raise ValueError("Duplicate patient-month records.")

        if splits["patient_id"].duplicated().any():
            raise ValueError("Duplicate patient split assignments.")

        if not splits["split"].isin(
            ["train", "validation", "test"]
        ).all():
            raise ValueError("Invalid split names.")

        if set(visits["patient_id"]) != set(splits["patient_id"]):
            raise ValueError("Patient manifest mismatch.")

        months = pd.to_numeric(visits["month"], errors="raise")

        if not np.isfinite(months).all() or (months < 0).any():
            raise ValueError("Invalid observation month.")

        egfr = pd.to_numeric(visits[self.EGFR], errors="raise")

        if not np.isfinite(egfr).all() or (egfr <= 0).any():
            raise ValueError("Invalid eGFR values.")

    def get_patient_timeline(self, patient_id):

        if self.timeline is None:
            raise RuntimeError("Build timeline first.")

        patient = self.timeline[
            self.timeline["patient_id"] == patient_id
        ].copy()

        if patient.empty:
            raise ValueError(f"Unknown patient: {patient_id}")

        return patient.reset_index(drop=True)

    def snapshot(self, patient_id, as_of_month):

        as_of_month = float(as_of_month)

        if not np.isfinite(as_of_month) or as_of_month < 0:
            raise ValueError("Invalid prediction cutoff.")

        patient = self.get_patient_timeline(patient_id)

        # Both observation and availability must
        # be on or before the prediction cutoff.
        snapshot = patient[
            (patient["observation_month"] <= as_of_month)
            & (patient["availability_month"] <= as_of_month)
        ].copy()

        return snapshot.reset_index(drop=True)

    def summary(self):

        if self.timeline is None:
            raise RuntimeError("Build timeline first.")

        df = self.timeline

        return {
            "total_patients": int(df["patient_id"].nunique()),
            "total_visits": int(len(df)),
            "minimum_month": int(df["month"].min()),
            "maximum_month": int(df["month"].max()),
            "duplicate_patient_months": int(
                df.duplicated(["patient_id", "month"]).sum()
            ),
            "missing_values": int(df.isna().sum().sum()),
            "availability_assumed_rows": int(
                df["availability_assumed"].sum()
            ),
            "patient_split_counts": (
                df.groupby("split")["patient_id"]
                .nunique()
                .to_dict()
            ),
            "visit_split_counts": (
                df["split"].value_counts().to_dict()
            ),
        }

    def save(self, output_path):

        if self.timeline is None:
            raise RuntimeError("Build timeline first.")

        output_path = Path(output_path)

        output_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self.timeline.to_csv(output_path, index=False)

        return output_path