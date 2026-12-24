import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

from timeline.timeline_builder import TimelineBuilder
from timeline.feature_builder import HistoricalFeatureBuilder


def main():

    print("=" * 65)
    print("PHASE 11B - HISTORICAL FEATURE BUILDER")
    print("=" * 65)

    builder = TimelineBuilder(

        longitudinal_path=(
            ROOT / "outputs/phase_07/"
            "synthetic_longitudinal.csv"
        ),

        split_manifest_path=(
            ROOT / "outputs/phase_09/"
            "synthetic_patient_split_manifest.csv"
        ),

        assume_same_month_availability=True,
    )

    builder.build()

    feature_builder = HistoricalFeatureBuilder(builder)

    patient_id = "SYN_000001"

    prediction_months = [0, 6, 12, 18, 24]

    records = []

    for month in prediction_months:

        features = feature_builder.build_features(
            patient_id=patient_id,
            as_of_month=month,
        )

        records.append(features)

    df = pd.DataFrame(records)

    display_columns = [
        "patient_id",
        "prediction_month",
        "latest_egfr",
        "egfr_mean",
        "egfr_change_6m",
        "egfr_change_12m",
        "egfr_slope_per_year",
        "latest_uacr",
        "visit_count",
        "max_observation_month",
        "max_availability_month",
    ]

    print("\nHISTORICAL FEATURES")

    print(
        df[display_columns]
        .round(4)
        .to_string(index=False)
    )

    output_dir = ROOT / "outputs/phase_11"

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    df.to_csv(
        output_dir / "sample_historical_features.csv",
        index=False,
    )

    print("\nMONTH 12 FEATURE SNAPSHOT")

    month12 = df[
        df["prediction_month"] == 12
    ]

    print(month12.T.to_string(header=False))

    print("\nTEMPORAL VALIDATION")

    if not (
        df["max_observation_month"]
        <= df["prediction_month"]
    ).all():
        raise ValueError("Observation cutoff failed.")

    if not (
        df["max_availability_month"]
        <= df["prediction_month"]
    ).all():
        raise ValueError("Availability cutoff failed.")

    print("Observation cutoff: PASS")
    print("Availability cutoff: PASS")

    print("\nGenerated features:", len(df.columns))

    print("\nPHASE 11B COMPLETED")


if __name__ == "__main__":
    main()