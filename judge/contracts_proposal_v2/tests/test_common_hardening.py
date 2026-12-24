"""Adversarial and hardening regression tests for provisional common contracts.

Tests marked as characterization tests document retained baseline behaviors and
known limitations rather than claiming those vulnerabilities are eliminated.
"""

import math

import pytest
from pydantic import ValidationError

from contracts.common import (
    METRIC_ABSOLUTE_TOLERANCE,
    SCHEMA_VERSION,
    InitialCampaignAttempt,
    NonNegativeFloat,
    NonNegativeInt,
    PortableId,
    Probability,
    StrictContract,
    _reject_windows_reserved_id,
)


class IdentifierContract(StrictContract):
    identifier: PortableId


class NumericContract(StrictContract):
    count: NonNegativeInt = 0
    metric: NonNegativeFloat = 0.0
    probability: Probability = 0.5


class OuterContract(StrictContract):
    inner: IdentifierContract


class TupleFieldContract(StrictContract):
    tags: tuple[PortableId, ...]


# ---------------------------------------------------------------------------
# A. Windows reserved identifiers and PortableId boundaries
# ---------------------------------------------------------------------------

WINDOWS_RESERVED_22 = (
    ["con", "prn", "aux", "nul"]
    + [f"com{i}" for i in range(1, 10)]
    + [f"lpt{i}" for i in range(1, 10)]
)


@pytest.mark.parametrize("reserved_id", WINDOWS_RESERVED_22)
def test_windows_reserved_identifiers_rejected(reserved_id):
    assert len(WINDOWS_RESERVED_22) == 22
    with pytest.raises(ValidationError):
        IdentifierContract(identifier=reserved_id)


@pytest.mark.parametrize(
    "mixed_case_reserved",
    ["CON", "Con", "PRN", "Prn", "AUX", "Aux", "NUL", "Nul", "COM1", "CoM9", "LPT1", "LpT9"],
)
def test_windows_reserved_identifiers_uppercase_and_mixed_case_rejected(mixed_case_reserved):
    with pytest.raises(ValidationError):
        IdentifierContract(identifier=mixed_case_reserved)
    # Direct validator check ensures case-insensitive comparison independent of regex.
    with pytest.raises(ValueError, match="Reserved portable identifier"):
        _reject_windows_reserved_id(mixed_case_reserved)


@pytest.mark.parametrize("valid_id", ["con-1", "aux_model", "com10", "lpt10", "a", "0", "a" * 64])
def test_valid_portable_identifiers_and_length_boundaries_accepted(valid_id):
    model = IdentifierContract(identifier=valid_id)
    assert model.identifier == valid_id


@pytest.mark.parametrize(
    "invalid_id",
    [
        "",
        "a" * 65,
        " abc",
        "abc ",
        "ab c",
        "abc\n",
        "abc\t",
        "\rabc",
        "a/b",
        "a\\b",
        "../a",
        "-abc",
        "_abc",
    ],
)
def test_portable_identifier_invalid_boundaries_whitespace_and_paths_rejected(invalid_id):
    with pytest.raises(ValidationError):
        IdentifierContract(identifier=invalid_id)


# ---------------------------------------------------------------------------
# B. Numerical constraints
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", [0, 1, 42, 10**9])
def test_non_negative_int_valid(value):
    assert NumericContract(count=value).count == value


@pytest.mark.parametrize("value", [-1, -100, True, False, "0", "1", 0.0, 1.5])
def test_non_negative_int_invalid(value):
    with pytest.raises(ValidationError):
        NumericContract(count=value)


@pytest.mark.parametrize("value", [0.0, 1e-12, 0.5, 1234.567])
def test_non_negative_float_valid(value):
    assert NumericContract(metric=value).metric == value


@pytest.mark.parametrize(
    "value",
    [-0.0001, -1.0, float("nan"), float("inf"), float("-inf"), True, False, "0.0", "1.5"],
)
def test_non_negative_float_invalid(value):
    with pytest.raises(ValidationError):
        NumericContract(metric=value)


@pytest.mark.parametrize("probability", [0.0, 0.5, 1.0])
def test_probability_boundaries_accepted(probability):
    assert NumericContract(probability=probability).probability == probability


def test_characterization_integer_inputs_accepted_by_strict_float_fields():
    """Characterization test: Pydantic strict float fields retain acceptance of int inputs."""
    model = NumericContract(metric=5, probability=1)
    assert model.metric == 5.0
    assert model.probability == 1.0
    assert isinstance(model.metric, float)
    assert isinstance(model.probability, float)

    zero_prob = NumericContract(probability=0)
    assert zero_prob.probability == 0.0
    assert isinstance(zero_prob.probability, float)


def test_characterization_negative_zero_remains_numerically_valid():
    """Characterization test: negative zero is retained as numerically valid by baseline floats."""
    model = NumericContract(metric=-0.0, probability=-0.0)
    assert model.metric == 0.0
    assert model.probability == 0.0
    assert math.copysign(1.0, model.metric) == -1.0
    assert math.copysign(1.0, model.probability) == -1.0


# ---------------------------------------------------------------------------
# C. Version and tolerance
# ---------------------------------------------------------------------------


def test_version_and_absolute_tolerance_exact():
    assert SCHEMA_VERSION == "1.0.0"
    assert METRIC_ABSOLUTE_TOLERANCE == 1e-6


# ---------------------------------------------------------------------------
# D. Default validation and boundary revalidation
# ---------------------------------------------------------------------------


def test_invalid_default_rejected_on_instantiation():
    class InvalidDefaultContract(StrictContract):
        attempt: InitialCampaignAttempt = 99

    with pytest.raises(ValidationError):
        InvalidDefaultContract()

    assert InvalidDefaultContract(attempt=2).attempt == 2


def test_corrupted_model_construct_rejected_at_model_boundaries():
    corrupted = IdentifierContract.model_construct(identifier="con")

    with pytest.raises(ValidationError):
        OuterContract(inner=corrupted)

    with pytest.raises(ValidationError):
        OuterContract.model_validate({"inner": corrupted})


def test_invalid_model_copy_update_rejected_when_explicitly_revalidated():
    valid = IdentifierContract(identifier="valid-id")
    unvalidated_copy = valid.model_copy(update={"identifier": "nul"})

    with pytest.raises(ValidationError):
        IdentifierContract.model_validate(unvalidated_copy)


def test_characterization_unvalidated_model_construct_and_model_copy_bypass():
    """Characterization test: model_construct and model_copy(update=...) bypass validation unless revalidated."""
    constructed = IdentifierContract.model_construct(identifier="CON")
    assert constructed.identifier == "CON"

    valid = IdentifierContract(identifier="valid-id")
    copied = valid.model_copy(update={"identifier": "aux"})
    assert copied.identifier == "aux"


def test_unknown_fields_rejected_at_boundaries():
    with pytest.raises(ValidationError):
        IdentifierContract(identifier="valid-id", extra_field="unexpected")

    with pytest.raises(ValidationError):
        OuterContract.model_validate({"inner": {"identifier": "valid-id", "unexpected": 1}})


# ---------------------------------------------------------------------------
# E. Immutability safeguards and limitations
# ---------------------------------------------------------------------------


def test_immutable_tuple_field_cannot_be_mutated_in_place():
    model = TupleFieldContract(tags=("alpha", "beta"))

    with pytest.raises(ValidationError):
        model.tags = ("gamma",)

    with pytest.raises(AttributeError):
        model.tags.append("gamma")  # type: ignore[attr-defined]

    assert model.tags == ("alpha", "beta")


def test_characterization_frozen_model_with_mutable_containers_remains_vulnerable():
    """Characterization test: frozen=True does not prevent in-place mutation of nested list/dict values."""

    class MutableContainerContract(StrictContract):
        items: list[PortableId]
        metadata: dict[str, NonNegativeInt]

    model = MutableContainerContract(items=["item-1"], metadata={"step": 1})
    model.items.append("con")  # Bypassed validation and shallow freeze.
    model.metadata["step"] = -5  # Bypassed validation and shallow freeze.

    assert model.items == ["item-1", "con"]
    assert model.metadata == {"step": -5}
