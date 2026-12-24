from copy import copy

import pandas as pd

from timeline.feature_builder import HistoricalFeatureBuilder


class TruncationReplay:

    def __init__(self, timeline_builder):

        self.timeline_builder = timeline_builder

    def run(self, landmarks, sample_size=300, seed=42):

        if landmarks.empty:
            raise ValueError("No landmarks for replay.")

        sample = landmarks.sample(
            n=min(sample_size, len(landmarks)),
            random_state=seed,
        )

        full_builder = HistoricalFeatureBuilder(
            self.timeline_builder
        )

        results = []

        for row in sample.itertuples(index=False):

            patient_id = row.patient_id
            cutoff = row.prediction_month

            full_features = full_builder.build_features(
                patient_id,
                cutoff,
            )

            patient = self.timeline_builder.get_patient_timeline(
                patient_id
            )

            # Physically remove future and unavailable records.
            truncated = patient[
                (patient["observation_month"] <= cutoff)
                & (patient["availability_month"] <= cutoff)
            ].copy()

            replay_timeline = copy(self.timeline_builder)

            replay_timeline.timeline = truncated

            replay_builder = HistoricalFeatureBuilder(
                replay_timeline
            )

            replay_features = replay_builder.build_features(
                patient_id,
                cutoff,
            )

            try:

                full_df = pd.DataFrame([full_features])

                replay_df = pd.DataFrame([replay_features])

                pd.testing.assert_frame_equal(
                    full_df,
                    replay_df,
                    check_exact=False,
                    rtol=1e-8,
                    atol=1e-10,
                )

                status = "PASS"
                details = ""

            except AssertionError as error:

                status = "FAIL"
                details = str(error)

            results.append({
                "landmark_id": row.landmark_id,
                "patient_id": patient_id,
                "prediction_month": cutoff,
                "split": row.split,
                "original_visits": len(patient),
                "truncated_visits": len(truncated),
                "removed_visits": len(patient) - len(truncated),
                "status": status,
                "details": details,
            })

        return pd.DataFrame(results)