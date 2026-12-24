"""Centralized primary research model & demonstration risk-band configuration.

Notice:
- The embedded published bundle (`origin/gh-pages @ 4b6c2c9`) provides
  GradientBoostingClassifier (55 trees) and LogisticRegression (23 features).
- GradientBoostingClassifier is configured as the single primary demonstration
  model for staff-facing research predictions (`simulated_decline_5pct_12m`).
- The three-level risk bands below are research demonstration categories only,
  NOT clinically validated medical risk thresholds.
"""
from __future__ import annotations

import math
from typing import Literal

PRIMARY_RESEARCH_MODEL_KEY = "gradient_boosting"
PRIMARY_RESEARCH_MODEL_IDENTITY = "GradientBoostingClassifier (55 trees, published POC)"
RISK_BAND_CONFIG_VERSION = "demo-bands-v1"

RiskBandCode = Literal["LOW", "MODERATE", "HIGH"]
RiskBandLabel = Literal["Low Risk", "Moderate Risk", "High Risk"]


def validate_probability(value: object) -> float:
    """Validate that a model output probability is finite and within [0.0, 1.0]."""
    if value is None or isinstance(value, bool):
        raise ValueError("Model probability is missing or non-numeric.")
    try:
        prob = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValueError("Model probability could not be parsed as float.") from exc
    if not math.isfinite(prob) or prob < 0.0 or prob > 1.0:
        raise ValueError(f"Model probability {prob!r} must be finite and within [0.0, 1.0].")
    return prob


def classify_research_risk(probability: float) -> tuple[RiskBandCode, RiskBandLabel, float]:
    """Classify full-precision probability p in [0, 1] using demo-bands-v1.

    Bands (full precision):
      LOW:      0.00 <= p < 0.30  -> "Low Risk"
      MODERATE: 0.30 <= p < 0.70  -> "Moderate Risk"
      HIGH:     0.70 <= p <= 1.00 -> "High Risk"
    """
    p = validate_probability(probability)
    score_percent = round(p * 100.0, 6)
    if p < 0.30:
        return "LOW", "Low Risk", score_percent
    if p < 0.70:
        return "MODERATE", "Moderate Risk", score_percent
    return "HIGH", "High Risk", score_percent
