import numpy as np
import pandas as pd


class LandmarkBuilder:

    EGFR = "egfr_ml_min_1_73m2"

    def __init__(
        self,
        timeline_builder,
        feature_builder,
        horizon_months=12,
    ):

        self.timeline_builder = timeline_builder
        self.feature_builder = feature_builder
        self.horizon_months = horizon_months

        if horizon_months <= 0:
            raise ValueError("Invalid prediction horizon.")

    def build(self):

        timeline = self.timeline_builder.timeline

        if timeline is None:
            raise RuntimeError("Build timeline first.")

        feature_records = []
        label_records = []
        eligibility_records = []

        total_patients = timeline["patient_id"].nunique()

        for index, (patient_id, patient) in enumerate(
            timeline.groupby("patient_id", sort=False),
            start=1,
        ):

            patient = patient.sort_values(
                "observation_month"
            )

            observations = patient.set_index(
                "observation_month"
            )

            for _, current in patient.iterrows():

                month = int(current["observation_month"])

                outcome_month = month + self.horizon_months

                landmark_id = f"{patient_id}_M{month:02d}"

                eligibility = {
                    "landmark_id": landmark_id,
                    "patient_id": patient_id,
                    "prediction_month": month,
                    "outcome_month": outcome_month,
                    "split": current["split"],
                    "eligible": False,
                    "reason": "",
                }

                # Current observation must be available
                # at the prediction cutoff.
                if current["availability_month"] > month:

                    eligibility["reason"] = (
                        "CURRENT_OBSERVATION_UNAVAILABLE"
                    )

                    eligibility_records.append(eligibility)

                    continue

                # Exact future observation required.
                if outcome_month not in observations.index:

                    eligibility["reason"] = (
                        "INSUFFICIENT_FOLLOWUP"
                    )

                    eligibility_records.append(eligibility)

                    continue

                future = observations.loc[outcome_month]

                current_egfr = float(current[self.EGFR])

                future_egfr = float(future[self.EGFR])

                if (
                    not np.isfinite(current_egfr)
                    or not np.isfinite(future_egfr)
                    or current_egfr <= 0
                    or future_egfr <= 0
                ):

                    raise ValueError(
                        f"Invalid eGFR: {landmark_id}"
                    )

                # Historical information only.
                features = self.feature_builder.build_features(
                    patient_id=patient_id,
                    as_of_month=month,
                )

                features["landmark_id"] = landmark_id

                # Future information: labels only.
                decline_pct = (
                    (current_egfr - future_egfr)
                    / current_egfr
                ) * 100

                labels = {
                    "landmark_id": landmark_id,
                    "patient_id": patient_id,
                    "prediction_month": month,
                    "outcome_month": outcome_month,
                    "label_available_month": float(
                        future["availability_month"]
                    ),
                    "split": current["split"],
                    "future_egfr_12m": future_egfr,
                    "future_egfr_change_12m": (
                        future_egfr - current_egfr
                    ),
                    "future_egfr_decline_pct_12m": (
                        decline_pct
                    ),
                    "simulated_decline_5pct_12m": int(
                        decline_pct >= 5
                    ),
                    "simulated_decline_10pct_12m": int(
                        decline_pct >= 10
                    ),
                    "simulated_decline_15pct_12m": int(
                        decline_pct >= 15
                    ),
                    "simulated_decline_20pct_12m": int(
                        decline_pct >= 20
                    ),
                }

                feature_records.append(features)
                label_records.append(labels)

                eligibility["eligible"] = True
                eligibility["reason"] = "ELIGIBLE"

                eligibility_records.append(eligibility)

            if index % 1000 == 0:

                print(
                    f"Processed {index}/{total_patients} patients"
                )

        features_df = pd.DataFrame(feature_records)

        labels_df = pd.DataFrame(label_records)

        eligibility_df = pd.DataFrame(
            eligibility_records
        )

        return features_df, labels_df, eligibility_df