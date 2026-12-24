import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

from timeline.timeline_builder import TimelineBuilder
from timeline.feature_builder import HistoricalFeatureBuilder
from timeline.landmark_builder import LandmarkBuilder


def main():

    print("=" * 65)
    print("PHASE 11C - LANDMARK AND LABEL BUILDER")
    print("=" * 65)

    timeline_builder = TimelineBuilder(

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

    timeline_builder.build()

    feature_builder = HistoricalFeatureBuilder(
        timeline_builder
    )

    landmark_builder = LandmarkBuilder(
        timeline_builder,
        feature_builder,
        horizon_months=12,
    )

    print("\nBuilding patient landmarks...")

    features, labels, eligibility = landmark_builder.build()

    if features.empty or labels.empty:
        raise ValueError("No eligible landmarks generated.")

    print("\nVALIDATION CHECKS")

    assert not features["landmark_id"].duplicated().any()

    assert not labels["landmark_id"].duplicated().any()

    assert len(features) == len(labels)

    assert set(features["landmark_id"]) == set(
        labels["landmark_id"]
    )

    assert (
        features["max_observation_month"]
        <= features["prediction_month"]
    ).all()

    assert (
        features["max_availability_month"]
        <= features["prediction_month"]
    ).all()

    assert (
        labels["outcome_month"]
        - labels["prediction_month"]
        == 12
    ).all()

    assert (
        labels["label_available_month"]
        >= labels["outcome_month"]
    ).all()

    print("Unique landmarks: PASS")
    print("Feature-label alignment: PASS")
    print("Observation cutoff: PASS")
    print("Availability cutoff: PASS")
    print("Prediction horizon: PASS")

    # Check patient-level split integrity.
    patient_splits = features.groupby(
        "patient_id"
    )["split"].nunique()

    assert (patient_splits == 1).all()

    print("Patient split integrity: PASS")

    target_columns = [
        "simulated_decline_5pct_12m",
        "simulated_decline_10pct_12m",
        "simulated_decline_15pct_12m",
        "simulated_decline_20pct_12m",
    ]

    print("\nCLASS DISTRIBUTION")

    # Keep test outcomes out of development reports.
    development_labels = labels[
        labels["split"].isin(["train", "validation"])
    ]

    for target in target_columns:

        print(f"\n{target}")

        print(
            development_labels.groupby("split")[target]
            .agg(["count", "sum", "mean"])
            .to_string()
        )

    summary = {

        "total_landmarks": int(len(eligibility)),

        "eligible_landmarks": int(len(features)),

        "excluded_landmarks": int(
            (~eligibility["eligible"]).sum()
        ),

        "feature_columns": int(len(features.columns)),

        "label_columns": int(len(labels.columns)),

        "prediction_horizon_months": 12,

        "eligible_split_counts": (
            features["split"].value_counts().to_dict()
        ),

        "exclusion_reasons": (
            eligibility.loc[
                ~eligibility["eligible"], "reason"
            ].value_counts().to_dict()
        ),
    }

    output_dir = ROOT / "outputs/phase_11"

    output_dir.mkdir(parents=True, exist_ok=True)

    # Store features and labels separately.
    features.to_csv(
        output_dir / "landmark_features.csv",
        index=False,
    )

    labels.to_csv(
        output_dir / "landmark_labels.csv",
        index=False,
    )

    eligibility.to_csv(
        output_dir / "landmark_eligibility.csv",
        index=False,
    )

    with open(
        output_dir / "landmark_summary.json",
        "w",
        encoding="utf-8",
    ) as file:

        json.dump(summary, file, indent=4)

    print("\nLANDMARK SUMMARY")

    print(json.dumps(summary, indent=4))

    print("\nPHASE 11C COMPLETED")


if __name__ == "__main__":
    main()