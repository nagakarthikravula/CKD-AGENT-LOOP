import pandas as pd

from timeline.leakage_validator import LeakageValidator


def run_red_team(features, labels, manifest):

    results = []

    def record(attack, accepted):

        detected = not accepted

        results.append({
            "attack": attack,
            "status": "PASS" if detected else "FAIL",
            "leakage_detected": detected,
        })

    # Attack 1: Add unauthorized future feature.
    attacked = features.copy()

    attacked["next_year_egfr"] = 50.0

    validator = LeakageValidator(
        attacked, labels, manifest
    )

    record(
        "Future feature injection",
        validator.check_feature_allowlist(),
    )

    # Attack 2: Future observation timestamp.
    attacked = features.copy()

    idx = attacked.index[0]

    attacked.loc[idx, "max_observation_month"] = (
        attacked.loc[idx, "prediction_month"] + 6
    )

    validator = LeakageValidator(
        attacked, labels, manifest
    )

    record(
        "Future observation",
        validator.check_observation_cutoff(),
    )

    # Attack 3: Delayed data availability.
    attacked = features.copy()

    attacked.loc[idx, "max_availability_month"] = (
        attacked.loc[idx, "prediction_month"] + 1
    )

    validator = LeakageValidator(
        attacked, labels, manifest
    )

    record(
        "Unavailable data injection",
        validator.check_availability_cutoff(),
    )

    # Attack 4: Incorrect patient split.
    attacked = features.copy()

    original = attacked.loc[idx, "split"]

    attacked.loc[idx, "split"] = (
        "test" if original != "test" else "train"
    )

    validator = LeakageValidator(
        attacked, labels, manifest
    )

    record(
        "Patient split contamination",
        validator.check_patient_splits(),
    )

    # Attack 5: Incorrect label mapping.
    attacked_labels = labels.copy()

    label_idx = attacked_labels.index[0]

    attacked_labels.loc[label_idx, "prediction_month"] += 6

    validator = LeakageValidator(
        features, attacked_labels, manifest
    )

    record(
        "Label misalignment",
        validator.check_feature_label_alignment(),
    )

    return pd.DataFrame(results)