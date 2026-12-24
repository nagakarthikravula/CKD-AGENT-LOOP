"""Regression tests for provisional common contract types."""

import pytest
from pydantic import ValidationError

from contracts.common import (
    AttemptNumber,
    InitialCampaignAttempt,
    PortableId,
    Probability,
    SchemaVersion,
    Sha256Hex,
    StrictContract,
)


class ExampleContract(StrictContract):
    schema_version: SchemaVersion = "1.0.0"
    campaign_id: PortableId
    artifact_sha256: Sha256Hex
    attempt: InitialCampaignAttempt
    probability: Probability


class GeneralAttemptContract(StrictContract):
    attempt: AttemptNumber


def valid_payload():
    return {
        "schema_version": "1.0.0",
        "campaign_id": "campaign-001",
        "artifact_sha256": "a" * 64,
        "attempt": 1,
        "probability": 0.75,
    }


def test_valid_contract():
    result = ExampleContract(**valid_payload())
    assert result.campaign_id == "campaign-001"
    assert result.attempt == 1
    assert result.probability == 0.75


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", "2.0.0"),
        ("campaign_id", ""),
        ("campaign_id", "../campaign"),
        ("campaign_id", "campaign/001"),
        ("campaign_id", "CAMPAIGN-001"),
        ("artifact_sha256", "a" * 63),
        ("artifact_sha256", "a" * 65),
        ("artifact_sha256", "g" * 64),
        ("artifact_sha256", "A" * 64),
        ("attempt", 0),
        ("attempt", 3),
        ("attempt", True),
        ("attempt", "1"),
        ("probability", -0.01),
        ("probability", 1.01),
        ("probability", float("nan")),
        ("probability", float("inf")),
        ("probability", "0.75"),
        ("probability", True),
    ],
)
def test_invalid_values_rejected(field, value):
    payload = valid_payload()
    payload[field] = value

    with pytest.raises(ValidationError):
        ExampleContract(**payload)


def test_unknown_field_rejected():
    payload = valid_payload()
    payload["unexpected_field"] = True

    with pytest.raises(ValidationError):
        ExampleContract(**payload)


def test_contract_is_frozen():
    result = ExampleContract(**valid_payload())

    with pytest.raises(ValidationError):
        result.attempt = 2


@pytest.mark.parametrize("probability", [0.0, 0.5, 1.0])
def test_probability_boundaries(probability):
    payload = valid_payload()
    payload["probability"] = probability

    result = ExampleContract(**payload)
    assert result.probability == probability


def test_second_attempt_allowed():
    payload = valid_payload()
    payload["attempt"] = 2

    assert ExampleContract(**payload).attempt == 2


@pytest.mark.parametrize("attempt", [1, 3, 10000])
def test_general_attempt_range(attempt):
    assert GeneralAttemptContract(attempt=attempt).attempt == attempt


@pytest.mark.parametrize("attempt", [0, 10001, True, "1"])
def test_invalid_general_attempt(attempt):
    with pytest.raises(ValidationError):
        GeneralAttemptContract(attempt=attempt)
