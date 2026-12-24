import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

from timeline.timeline_builder import TimelineBuilder


def main():

    print("=" * 65)
    print("PHASE 11 - CKD TIMELINE BUILDER")
    print("=" * 65)

    builder = TimelineBuilder(

        longitudinal_path=(
            ROOT / "outputs/phase_07/synthetic_longitudinal.csv"
        ),

        split_manifest_path=(
            ROOT / "outputs/phase_09/"
            "synthetic_patient_split_manifest.csv"
        ),

        assume_same_month_availability=True,
    )

    print("\nBuilding patient timelines...")

    builder.build()

    summary = builder.summary()

    print("\nTIMELINE SUMMARY")

    print(json.dumps(summary, indent=4))

    output_dir = ROOT / "outputs/phase_11"

    output_dir.mkdir(parents=True, exist_ok=True)

    builder.save(output_dir / "patient_timeline.csv")

    with open(
        output_dir / "timeline_summary.json",
        "w",
        encoding="utf-8",
    ) as file:

        json.dump(summary, file, indent=4)

    patient_id = "SYN_000001"

    print("\nCOMPLETE PATIENT TIMELINE")

    columns = [
        "patient_id",
        "observation_month",
        "availability_month",
        "egfr_ml_min_1_73m2",
        "uacr_mg_g",
    ]

    full_timeline = builder.get_patient_timeline(patient_id)

    print(full_timeline[columns].to_string(index=False))

    print("\nPATIENT SNAPSHOT AT MONTH 12")

    snapshot = builder.snapshot(
        patient_id=patient_id,
        as_of_month=12,
    )

    print(snapshot[columns].to_string(index=False))

    snapshot.to_csv(
        output_dir / "sample_snapshot_month_12.csv",
        index=False,
    )

    print("\nTEMPORAL CUTOFF CHECK")

    if snapshot.empty:
        raise ValueError("Sample snapshot is empty.")

    assert (snapshot["observation_month"] <= 12).all()

    assert (snapshot["availability_month"] <= 12).all()

    print("Observation cutoff: PASS")
    print("Availability cutoff: PASS")
    print("Future visits excluded: PASS")

    print("\nPHASE 11 INITIAL TIMELINE BUILD COMPLETED")


if __name__ == "__main__":
    main()