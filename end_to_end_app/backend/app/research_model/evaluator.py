from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from typing import Any

EXPECTED_PUBLISHED_BUNDLE_SHA256 = (
    "3bbb3e014c32760deb9cfe18b405c77d9f201d46daf201285ea02fffd01a4102"
)
DEFAULT_BUNDLE_PATH = Path(__file__).resolve().parent / "model_bundle.json"


class BundleIntegrityError(RuntimeError):
    """Raised when the published model bundle is missing, malformed, or altered."""


def load_verified_published_bundle(
    bundle_path: Path | None = None,
) -> tuple[dict[str, Any], str]:
    target_path = bundle_path or DEFAULT_BUNDLE_PATH
    if not target_path.exists():
        raise BundleIntegrityError(
            f"Published model bundle not found at {target_path}."
        )
    raw = target_path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != EXPECTED_PUBLISHED_BUNDLE_SHA256:
        raise BundleIntegrityError(
            f"Published model bundle SHA-256 mismatch: expected {EXPECTED_PUBLISHED_BUNDLE_SHA256}, got {sha}."
        )
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise BundleIntegrityError("Published model bundle is invalid JSON.") from exc
    return data, sha


def compute_egfr_2021(scr: float, age: float, sex: str) -> float:
    is_female = sex.lower() == "female"
    kappa = 0.7 if is_female else 0.9
    alpha = -0.241 if is_female else -0.302
    sex_factor = 1.012 if is_female else 1.0
    ratio = max(0.05, scr) / kappa
    return (
        142.0
        * (min(ratio, 1.0) ** alpha)
        * (max(ratio, 1.0) ** -1.200)
        * (0.9938 ** age)
        * sex_factor
    )


def _sigmoid(z: float) -> float:
    c = max(-35.0, min(35.0, z))
    return 1.0 / (1.0 + math.exp(-c))


def _eval_tree(node: Any, row: list[float]) -> float:
    cur = node
    while isinstance(cur, dict):
        cur = cur["l"] if row[cur["f"]] <= cur["t"] else cur["r"]
    return float(cur)


def get_bundle_health(bundle_path: Path | None = None) -> dict[str, Any]:
    bundle, sha = load_verified_published_bundle(bundle_path)
    return {
        "status": "healthy",
        "service": "ckd-embedded-published-evaluator",
        "target": bundle["meta"]["target"],
        "published_bundle_available": True,
        "published_bundle_sha256": sha,
        "bundle_title": bundle["meta"]["title"],
        "feature_count": len(bundle["features"]),
        "features": list(bundle["features"]),
        "disclaimer": bundle["meta"]["disclaimer"],
    }


def evaluate_published_bundle(
    payload: dict[str, Any],
    bundle_path: Path | None = None,
) -> dict[str, Any]:
    bundle, sha = load_verified_published_bundle(bundle_path)

    scr = max(0.2, float(payload["serum_creatinine_mg_dl"]))
    u_alb = max(0.1, float(payload["urine_albumin_ug_ml"]))
    u_cr = max(1.0, float(payload["urine_creatinine_mg_dl"]))
    month = int(payload["month"])
    egfr_delta = 0.0 if month == 0 else float(payload["egfr_change_from_baseline"])

    age_years = float(payload["age_years"])
    sex = str(payload["sex"])
    egfr = compute_egfr_2021(scr, age_years, sex)
    uacr = (u_alb / u_cr) * 100.0
    abnormal = 1 if (egfr < 60.0 or uacr >= 30.0) else 0
    baseline_egfr = max(1.0, egfr - egfr_delta)
    decline_pct = 0.0 if month == 0 else ((baseline_egfr - egfr) / baseline_egfr) * 100.0

    feat_map: dict[str, float] = {
        "age_years": age_years,
        "sex_male": 1.0 if sex.lower() == "male" else 0.0,
        "bun_mg_dl": float(payload["bun_mg_dl"]),
        "serum_albumin_g_dl": float(payload["serum_albumin_g_dl"]),
        "bmi_kg_m2": float(payload["bmi_kg_m2"]),
        "hba1c_pct": float(payload["hba1c_pct"]),
        "glucose_mg_dl": float(payload["glucose_mg_dl"]),
        "potassium_mmol_l": float(payload["potassium_mmol_l"]),
        "sodium_mmol_l": float(payload["sodium_mmol_l"]),
        "uric_acid_mg_dl": float(payload["uric_acid_mg_dl"]),
        "systolic_bp_mmhg": float(payload["systolic_bp_mmhg"]),
        "diastolic_bp_mmhg": float(payload["diastolic_bp_mmhg"]),
        "hypertension_history": float(payload["hypertension_history"]),
        "diabetes_history": float(payload["diabetes_history"]),
        "serum_creatinine_mg_dl": scr,
        "urine_albumin_ug_ml": u_alb,
        "urine_creatinine_mg_dl": u_cr,
        "egfr_ml_min_1_73m2": egfr,
        "uacr_mg_g": uacr,
        "kidney_marker_abnormal": float(abnormal),
        "month": float(month),
        "egfr_change_from_baseline": egfr_delta,
        "egfr_decline_pct": decline_pct,
    }
    row = [feat_map[name] for name in bundle["features"]]

    lr = bundle["logistic_regression"]
    z = float(lr["intercept"])
    for val, coef, mean, scale in zip(row, lr["coef"], lr["mean"], lr["scale"]):
        z += float(coef) * ((val - float(mean)) / float(scale))
    lr_prob = _sigmoid(z)

    gb = bundle["gradient_boosting"]
    g_score = float(gb["init_log_odds"])
    lr_rate = float(gb["learning_rate"])
    for tree in gb["trees"]:
        g_score += lr_rate * _eval_tree(tree, row)
    gb_prob = _sigmoid(g_score)

    return {
        "prediction_executed": True,
        "execution_mode": "LIVE_PUBLISHED_MODEL_SYNTHETIC_RESEARCH_INFERENCE",
        "patient_id": str(payload.get("patient_id", "SYN-CUSTOM")),
        "target": bundle["meta"]["target"],
        "horizon_months": 12,
        "model_family": "GradientBoostingClassifier (55 trees) + LogisticRegression",
        "model_bundle_identity": bundle["meta"]["title"],
        "model_bundle_sha256": sha,
        "feature_vector": feat_map,
        "ordered_features": list(bundle["features"]),
        "gradient_boosting_probability": gb_prob,
        "gradient_boosting_class": 1 if gb_prob >= 0.5 else 0,
        "logistic_regression_probability": lr_prob,
        "logistic_regression_class": 1 if lr_prob >= 0.5 else 0,
        "derived_features": {
            "egfr_ml_min_1_73m2": round(egfr, 4),
            "uacr_mg_g": round(uacr, 4),
            "kidney_marker_abnormal": abnormal,
            "egfr_decline_pct": round(decline_pct, 4),
        },
        "predicted_at_utc": datetime.now(timezone.utc).isoformat(),
        "limitations": bundle["meta"]["disclaimer"],
    }
