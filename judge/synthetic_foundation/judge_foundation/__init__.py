"""Isolated synthetic Judge foundation package (M3-A17).

This package is NOT an official Judge runtime, NOT Shared V5, and contains ZERO
imports from shared, ml, agent, or contracts packages.
"""

from judge_foundation.errors import FoundationError, FoundationErrorCode
from judge_foundation.metrics import (
    CalibrationDiagnostics,
    MetricSummary,
    compute_binary_metrics,
    compute_calibration_diagnostics,
)

__all__ = [
    "CalibrationDiagnostics",
    "FoundationError",
    "FoundationErrorCode",
    "MetricSummary",
    "compute_binary_metrics",
    "compute_calibration_diagnostics",
]
