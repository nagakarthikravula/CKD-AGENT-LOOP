import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

from timeline.timeline_builder import TimelineBuilder
from timeline.leakage_validator import LeakageValidator
from timeline.truncation_replay import TruncationReplay
from timeline.red_team import run_red_team


def main():

    print("=" * 65)
    print("PHASE 11D - INDEPENDENT LEAKAGE VALIDATION")
    print("=" * 65)

    output_dir = ROOT / "outputs/phase_11"

    features = pd.read_csv(
        output_dir / "landmark_features.csv"
    )

    labels = pd.read_csv(
        output_dir / "landmark_labels.csv"
    )

    manifest_path = (
        ROOT / "outputs/phase_09/"
        "synthetic_patient_split_manifest.csv"
    )

    manifest = pd.read_csv(manifest_path)

    builder = TimelineBuilder(
        longitudinal_path=(
            ROOT / "outputs/phase_07/"
            "synthetic_longitudinal.csv"
        ),
        split_manifest_path=manifest_path,
        assume_same_month_availability=True,
    )

    builder.build()

    print("\n1. DATASET VALIDATION")

    validator = LeakageValidator(
        features,
        labels,
        manifest,
    )

    checks = validator.run_all(builder.timeline)

    print("\n2. TRUNCATION REPLAY")

    replay = TruncationReplay(builder)

    # Development records only for initial replay.
    development = features[
        features["split"].isin(["train", "validation"])
    ]

    replay_results = replay.run(
        development,
        sample_size=300,
        seed=42,
    )

    print(replay_results["status"].value_counts())

    print("\n3. RED-TEAM TESTING")

    development_labels = labels[
        labels["split"].isin(["train", "validation"])
    ]

    attacks = run_red_team(
        development,
        development_labels,
        manifest,
    )

    print(attacks.to_string(index=False))

    checks.to_csv(
        output_dir / "leakage_validation_report.csv",
        index=False,
    )

    replay_results.to_csv(
        output_dir / "truncation_replay_report.csv",
        index=False,
    )

    attacks.to_csv(
        output_dir / "red_team_report.csv",
        index=False,
    )

    passed = bool(
        (checks["status"] == "PASS").all()
        and (replay_results["status"] == "PASS").all()
        and (attacks["status"] == "PASS").all()
    )

    summary = {
        "dataset_checks": len(checks),
        "dataset_checks_passed": int(
            (checks["status"] == "PASS").sum()
        ),
        "replay_cases": len(replay_results),
        "replay_cases_passed": int(
            (replay_results["status"] == "PASS").sum()
        ),
        "red_team_attacks": len(attacks),
        "red_team_attacks_detected": int(
            attacks["leakage_detected"].sum()
        ),
        "availability_assumed": True,
        "scope": "Synthetic timeline POC",
        "status": "PASS" if passed else "FAIL",
    }

    with open(
        output_dir / "leakage_summary.json",
        "w",
        encoding="utf-8",
    ) as file:

        json.dump(summary, file, indent=4)

    print("\nFINAL VALIDATION SUMMARY")

    print(json.dumps(summary, indent=4))

    if not passed:
        raise RuntimeError("Leakage validation failed.")

    print("\nPHASE 11D COMPLETED")


if __name__ == "__main__":
    main()