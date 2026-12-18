"""Deterministic 21,000-row synthetic scale fixture generator (7,000 patients x 3 landmarks, zero actual data)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO_ROOT / "data" / "schema" / "feature_schema.json"
GENERATOR_VERSION = "syn-scale-gen-v1"
DEFAULT_SEED = 42021
DEFAULT_FIXTURE_ID = "syn-7000pat-21000row-v1"


def generate_synthetic_scale_fixture(
    output_csv: Path,
    *,
    num_patients: int = 7000,
    positive_targets: int = 5305,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Deterministically generate a valid synthetic 21,000-row V2-shape CSV matching schema & exact missingness."""
    fs = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    predictors: list[str] = fs["predictor_columns"]
    meta_cols: list[str] = fs["metadata_columns"]
    target_col = "simulated_decline_5pct_12m"
    header = [*meta_cols, *predictors, target_col]

    rng = random.Random(seed)
    total_rows = num_patients * 3
    if not (0 <= positive_targets <= total_rows):
        raise ValueError("positive_targets out of bounds.")

    targets = [1] * positive_targets + [0] * (total_rows - positive_targets)
    rng.shuffle(targets)

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    row_idx = 0
    with output_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for p_i in range(1, num_patients + 1):
            pid = f"SYN-PAT-{p_i:05d}"
            sex = "female" if (p_i + int(rng.random() * 2)) % 2 == 0 else "male"
            age_base = round(40.0 + rng.random() * 42.0, 2)
            diab = 1 if rng.random() < 0.35 else 0
            htn = 1 if rng.random() < 0.50 else 0
            for pm in (0, 6, 12):
                lm_id = f"SYN-LM-{p_i:05d}-M{pm:02d}"
                egfr12 = "" if pm in (0, 6) else f"{rng.uniform(-12.0, 8.0):.10f}"
                egfr6 = "" if pm == 0 else f"{rng.uniform(-8.0, 6.0):.10f}"
                egfr_slope = "" if pm == 0 else f"{rng.uniform(-10.0, 5.0):.10f}"
                egfr_std = "" if pm == 0 else f"{rng.uniform(0.5, 9.0):.10f}"
                uacr_slope = "" if pm == 0 else f"{rng.uniform(-20.0, 40.0):.10f}"

                vals: dict[str, Any] = {
                    "landmark_id": lm_id,
                    "patient_id": pid,
                    "prediction_month": str(pm),
                    "split": "train",
                    "age_years": f"{age_base + pm / 12.0:.10f}",
                    "bmi_kg_m2": f"{rng.uniform(19.0, 38.0):.10f}",
                    "bun_mg_dl": f"{rng.uniform(8.0, 42.0):.10f}",
                    "diabetes_history": str(diab),
                    "diastolic_bp_mmhg": f"{rng.uniform(62.0, 98.0):.10f}",
                    "egfr_change_12m": egfr12,
                    "egfr_change_6m": egfr6,
                    "egfr_max": f"{rng.uniform(45.0, 115.0):.10f}",
                    "egfr_mean": f"{rng.uniform(40.0, 105.0):.10f}",
                    "egfr_min": f"{rng.uniform(25.0, 95.0):.10f}",
                    "egfr_slope_per_year": egfr_slope,
                    "egfr_std": egfr_std,
                    "glucose_mg_dl": f"{rng.uniform(75.0, 210.0):.10f}",
                    "hba1c_pct": f"{rng.uniform(4.8, 9.8):.10f}",
                    "history_duration_months": f"{float(24 + pm):.10f}",
                    "hypertension_history": str(htn),
                    "kidney_marker_abnormal": str(1 if (diab and htn) else 0),
                    "latest_egfr": f"{rng.uniform(30.0, 105.0):.10f}",
                    "latest_uacr": f"{rng.uniform(5.0, 450.0):.10f}",
                    "mean_diastolic_bp": f"{rng.uniform(65.0, 94.0):.10f}",
                    "mean_glucose": f"{rng.uniform(80.0, 195.0):.10f}",
                    "mean_hba1c": f"{rng.uniform(5.0, 9.2):.10f}",
                    "mean_systolic_bp": f"{rng.uniform(110.0, 158.0):.10f}",
                    "months_since_last_visit": "0.0",
                    "potassium_mmol_l": f"{rng.uniform(3.6, 5.4):.10f}",
                    "serum_albumin_g_dl": f"{rng.uniform(3.2, 4.9):.10f}",
                    "serum_creatinine_mg_dl": f"{rng.uniform(0.6, 2.4):.10f}",
                    "sex": sex,
                    "sodium_mmol_l": f"{rng.uniform(135.0, 145.0):.10f}",
                    "systolic_bp_mmhg": f"{rng.uniform(108.0, 165.0):.10f}",
                    "uacr_max": f"{rng.uniform(10.0, 500.0):.10f}",
                    "uacr_mean": f"{rng.uniform(8.0, 380.0):.10f}",
                    "uacr_slope_per_year": uacr_slope,
                    "uric_acid_mg_dl": f"{rng.uniform(3.2, 8.8):.10f}",
                    "urine_albumin_ug_ml": f"{rng.uniform(4.0, 350.0):.10f}",
                    "urine_creatinine_mg_dl": f"{rng.uniform(40.0, 220.0):.10f}",
                    "visit_count": str(3 + (pm // 6) * 2),
                    target_col: str(targets[row_idx]),
                }
                w.writerow([vals[c] for c in header])
                row_idx += 1

    raw = output_csv.read_bytes()
    return {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "fixture_id": DEFAULT_FIXTURE_ID,
        "output_path": str(output_csv),
        "size_bytes": len(raw),
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "row_count": total_rows,
        "patient_count": num_patients,
        "positive_count": positive_targets,
        "negative_count": total_rows - positive_targets,
        "feature_count": len(predictors),
        "missingness_counts": {
            "egfr_change_12m": num_patients * 2,
            "egfr_change_6m": num_patients,
            "egfr_slope_per_year": num_patients,
            "egfr_std": num_patients,
            "uacr_slope_per_year": num_patients,
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "runtime" / "development" / "fixtures" / "syn_7000pat_21000row_v1" / "synthetic_train.csv",
    )
    args = ap.parse_args(argv)
    meta = generate_synthetic_scale_fixture(args.output)
    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
