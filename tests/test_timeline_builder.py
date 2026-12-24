import sys
from copy import copy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT))

from timeline.timeline_builder import TimelineBuilder
from timeline.feature_builder import HistoricalFeatureBuilder
from timeline.leakage_validator import LeakageValidator
from timeline.truncation_replay import TruncationReplay
from timeline.red_team import run_red_team


@pytest.fixture(scope="module")
def builder():

    obj = TimelineBuilder(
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

    obj.build()

    return obj


@pytest.fixture(scope="module")
def feature_builder(builder):

    return HistoricalFeatureBuilder(builder)


@pytest.fixture(scope="module")
def datasets():

    output = ROOT / "outputs/phase_11"

    features = pd.read_csv(
        output / "landmark_features.csv"
    )

    labels = pd.read_csv(
        output / "landmark_labels.csv"
    )

    manifest = pd.read_csv(
        ROOT / "outputs/phase_09/"
        "synthetic_patient_split_manifest.csv"
    )

    return features, labels, manifest


def test_patient_count(builder):

    assert builder.timeline["patient_id"].nunique() == 10000


def test_visit_count(builder):

    assert len(builder.timeline) == 50000


def test_unique_patient_month(builder):

    assert not builder.timeline.duplicated(
        ["patient_id", "observation_month"]
    ).any()


def test_timeline_missing_values(builder):

    assert not builder.timeline.isna().any().any()


def test_timeline_duration(builder):

    assert builder.timeline["observation_month"].min() == 0

    assert builder.timeline["observation_month"].max() == 24


def test_patient_split_integrity(builder):

    counts = builder.timeline.groupby(
        "patient_id"
    )["split"].nunique()

    assert (counts == 1).all()


@pytest.mark.parametrize(
    "cutoff,expected_visits",
    [
        (0, 1),
        (6, 2),
        (12, 3),
        (18, 4),
        (24, 5),
    ],
)
def test_snapshot_visit_count(
    builder,
    cutoff,
    expected_visits,
):

    snapshot = builder.snapshot(
        "SYN_000001",
        cutoff,
    )

    assert len(snapshot) == expected_visits


def test_observation_cutoff(builder):

    snapshot = builder.snapshot(
        "SYN_000001",
        12,
    )

    assert (
        snapshot["observation_month"] <= 12
    ).all()


def test_availability_cutoff(builder):

    snapshot = builder.snapshot(
        "SYN_000001",
        12,
    )

    assert (
        snapshot["availability_month"] <= 12
    ).all()


def test_delayed_availability(builder):

    delayed_builder = copy(builder)

    delayed_builder.timeline = builder.timeline.copy()

    mask = (
        (
            delayed_builder.timeline["patient_id"]
            == "SYN_000001"
        )
        & (
            delayed_builder.timeline["observation_month"]
            == 12
        )
    )

    assert mask.sum() == 1

    # Month 12 observation becomes available at month 13.
    delayed_builder.timeline.loc[
        mask, "availability_month"
    ] = 13

    snapshot = delayed_builder.snapshot(
        "SYN_000001",
        12,
    )

    assert len(snapshot) == 2

    assert 12 not in snapshot["observation_month"].values

    later_snapshot = delayed_builder.snapshot(
        "SYN_000001",
        13,
    )

    assert len(later_snapshot) == 3


def test_unknown_patient(builder):

    with pytest.raises(ValueError):

        builder.snapshot(
            "INVALID_PATIENT",
            12,
        )


def test_invalid_cutoff(builder):

    with pytest.raises(ValueError):

        builder.snapshot(
            "SYN_000001",
            -1,
        )


def test_latest_egfr(feature_builder):

    features = feature_builder.build_features(
        "SYN_000001",
        12,
    )

    assert np.isclose(
        features["latest_egfr"],
        65.5134,
    )


def test_historical_change(feature_builder):

    features = feature_builder.build_features(
        "SYN_000001",
        12,
    )

    assert np.isclose(
        features["egfr_change_6m"],
        0.0709,
    )

    assert np.isclose(
        features["egfr_change_12m"],
        -0.9183,
    )


def test_insufficient_history(feature_builder):

    features = feature_builder.build_features(
        "SYN_000001",
        0,
    )

    assert np.isnan(
        features["egfr_change_6m"]
    )

    assert np.isnan(
        features["egfr_change_12m"]
    )

    assert np.isnan(
        features["egfr_slope_per_year"]
    )


def test_landmark_count(datasets):

    features, labels, _ = datasets

    assert len(features) == 30000

    assert len(labels) == 30000


def test_landmark_split_counts(datasets):

    features, _, _ = datasets

    assert features["split"].value_counts().to_dict() == {
        "train": 21000,
        "validation": 4500,
        "test": 4500,
    }


def test_feature_allowlist(datasets):

    features, labels, manifest = datasets

    validator = LeakageValidator(
        features,
        labels,
        manifest,
    )

    assert validator.check_feature_allowlist()


def test_feature_label_alignment(datasets):

    features, labels, manifest = datasets

    validator = LeakageValidator(
        features,
        labels,
        manifest,
    )

    assert validator.check_feature_label_alignment()


def test_label_integrity(builder, datasets):

    features, labels, manifest = datasets

    validator = LeakageValidator(
        features,
        labels,
        manifest,
    )

    assert validator.check_label_integrity(
        builder.timeline
    )


def test_future_feature_rejection(datasets):

    features, labels, manifest = datasets

    attacked = features.copy()

    attacked["future_egfr"] = 50.0

    validator = LeakageValidator(
        attacked,
        labels,
        manifest,
    )

    assert not validator.check_feature_allowlist()


def test_truncation_replay(builder, datasets):

    features, _, _ = datasets

    development = features[
        features["split"].isin(
            ["train", "validation"]
        )
    ]

    replay = TruncationReplay(builder)

    results = replay.run(
        development,
        sample_size=30,
        seed=42,
    )

    assert len(results) == 30

    assert (results["status"] == "PASS").all()


def test_red_team_attacks(datasets):

    features, labels, manifest = datasets

    features = features[
        features["split"].isin(
            ["train", "validation"]
        )
    ]

    labels = labels[
        labels["split"].isin(
            ["train", "validation"]
        )
    ]

    results = run_red_team(
        features,
        labels,
        manifest,
    )

    assert len(results) == 5

    assert results["leakage_detected"].all()


def test_saved_features_match_recomputation(
    feature_builder,
    datasets,
):

    features, _, _ = datasets

    development = features[
        features["split"].isin(
            ["train", "validation"]
        )
    ]

    sample = development.sample(
        n=30,
        random_state=42,
    )

    for _, row in sample.iterrows():

        rebuilt = feature_builder.build_features(
            row["patient_id"],
            row["prediction_month"],
        )

        for column in LeakageValidator.PREDICTORS:

            actual = row[column]

            expected = rebuilt[column]

            if pd.isna(expected):

                assert pd.isna(actual)

            elif isinstance(expected, str):

                assert actual == expected

            else:

                assert np.isclose(
                    actual,
                    expected,
                    rtol=1e-8,
                    atol=1e-10,
                )