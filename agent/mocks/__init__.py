"""Mock trainer and mock judge implementations for Phase 4-10 synthetic execution."""

from __future__ import annotations

import importlib
from typing import Any

from agent.mocks.judge import MockJudge
from agent.mocks.trainer import (
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_DEV_PATIENT_COUNT,
    SYNTHETIC_DEV_SAMPLE_COUNT,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    MockTrainer,
    build_synthetic_experiment_request,
)

__all__ = [
    "MockJudge",
    "MockSelectionJudge",
    "MockTrainer",
    "SYNTHETIC_DATASET_SHA256",
    "SYNTHETIC_DEV_PATIENT_COUNT",
    "SYNTHETIC_DEV_SAMPLE_COUNT",
    "SYNTHETIC_SPLIT_MANIFEST_SHA256",
    "build_synthetic_experiment_request",
    "make_synthetic_validation_feedback",
]


def __getattr__(name: str) -> Any:
    if name in ("MockSelectionJudge", "make_synthetic_validation_feedback"):
        mod = importlib.import_module("agent.mocks.selection_judge")
        return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
