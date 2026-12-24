"""Common types for the isolated Judge V2 contract proposal.

These types are provisional and are not authoritative V4 shared schemas.
"""

from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)


SCHEMA_VERSION = "1.0.0"
METRIC_ABSOLUTE_TOLERANCE = 1e-6

SchemaVersion = Literal["1.0.0"]

_WINDOWS_RESERVED_IDS = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)


def _reject_windows_reserved_id(value: str) -> str:
    """Reject Windows reserved device names using case-insensitive comparison."""
    if value.casefold() in _WINDOWS_RESERVED_IDS:
        raise ValueError("Reserved portable identifier")
    return value


PortableId = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=1,
        max_length=64,
        pattern=r"^[a-z0-9][a-z0-9_-]*$",
    ),
    AfterValidator(_reject_windows_reserved_id),
]

Sha256Hex = Annotated[
    str,
    StringConstraints(
        strict=True,
        min_length=64,
        max_length=64,
        pattern=r"^[a-f0-9]{64}$",
    ),
]

AttemptNumber = Annotated[
    int,
    Field(strict=True, ge=1, le=10000),
]

InitialCampaignAttempt = Annotated[
    int,
    Field(strict=True, ge=1, le=2),
]

Probability = Annotated[
    float,
    Field(
        strict=True,
        ge=0.0,
        le=1.0,
        allow_inf_nan=False,
    ),
]

NonNegativeInt = Annotated[
    int,
    Field(strict=True, ge=0),
]

NonNegativeFloat = Annotated[
    float,
    Field(
        strict=True,
        ge=0.0,
        allow_inf_nan=False,
    ),
]


class StrictContract(BaseModel):
    """Base model for isolated proposal contracts."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        frozen=True,
        validate_default=True,
        revalidate_instances="always",
        allow_inf_nan=False,
    )
