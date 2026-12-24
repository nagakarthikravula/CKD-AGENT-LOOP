"""Portable read-only Member 1 ML Evaluation Demo (publication-safe).

Safety guarantees:
- ZERO predictive or preprocessing fits.
- ZERO actual dataset opens.
- ZERO .joblib model deserializations.
- ZERO MLflow client mutations.
- ZERO internal workstation paths; uses repository-relative paths and env overrides.

Optional environment variables:
- CKD_DEMO_REPO_ROOT : override repository root (defaults to 2 levels above this file)
- CKD_DEMO_METRICS_JSON : optional path to five_model_comparison.json (falls back to embedded verified historical summary)
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

REPO = Path(os.environ.get("CKD_DEMO_REPO_ROOT", str(Path(__file__).resolve().parents[2])))

# Embedded verified historical Phase 9/10 pooled OOF development metrics (21,000 rows, 7,000 patients, threshold 0.50).
# AUROC is a threshold-independent ranking metric — NOT classification accuracy.
HISTORICAL_FIVE_MODEL = [
    {"display_label": "Dummy Prior", "role": "Baseline", "auroc": 0.4998, "auprc": 0.2525, "prec": None, "rec": 0.0000, "f1": 0.0000, "spec": 1.0000, "bal_acc": 0.5000, "brier": 0.1888, "tn": 15695, "fp": 0, "fn": 5305, "tp": 0, "ece": 0.0000, "delta_egfr": -0.2523},
    {"display_label": "eGFR-only LR", "role": "Baseline", "auroc": 0.7521, "auprc": 0.4766, "prec": 0.4281, "rec": 0.6833, "f1": 0.5264, "spec": 0.6915, "bal_acc": 0.6874, "brier": 0.2037, "tn": 10853, "fp": 4842, "fn": 1680, "tp": 3625, "ece": 0.2004, "delta_egfr": 0.0000},
    {"display_label": "Logistic Reg.", "role": "Primary", "auroc": 0.7913, "auprc": 0.5503, "prec": 0.4645, "rec": 0.6939, "f1": 0.5565, "spec": 0.7297, "bal_acc": 0.7118, "brier": 0.1865, "tn": 11452, "fp": 4243, "fn": 1624, "tp": 3681, "ece": 0.1838, "delta_egfr": 0.0392},
    {"display_label": "Random Forest", "role": "Primary", "auroc": 0.7998, "auprc": 0.5580, "prec": 0.4115, "rec": 0.8089, "f1": 0.5455, "spec": 0.6090, "bal_acc": 0.7090, "brier": 0.1881, "tn": 9559, "fp": 6136, "fn": 1014, "tp": 4291, "ece": 0.1891, "delta_egfr": 0.0477},
    {"display_label": "XGBoost", "role": "Primary", "auroc": 0.8216, "auprc": 0.5828, "prec": 0.5280, "rec": 0.6388, "f1": 0.5781, "spec": 0.8069, "bal_acc": 0.7229, "brier": 0.1556, "tn": 12665, "fp": 3030, "fn": 1916, "tp": 3389, "ece": 0.1056, "delta_egfr": 0.0695},
]


def _banner(title: str) -> None:
    print("\n" + "=" * 78)
    print(f"  {title}")
    print("=" * 78)


def _load_metrics() -> tuple[list[dict], str]:
    custom = os.environ.get("CKD_DEMO_METRICS_JSON")
    if custom and Path(custom).exists():
        raw = json.loads(Path(custom).read_text(encoding="utf-8"))
        out = []
        for r in raw:
            out.append({
                "display_label": r["display_label"],
                "role": "Baseline" if "BASELINE" in str(r["role"]) else "Primary",
                "auroc": r["pooled_oof_auroc"],
                "auprc": r["pooled_oof_auprc"],
                "prec": r["pooled_oof_precision"],
                "rec": r["pooled_oof_recall"],
                "f1": r["pooled_oof_f1"],
                "spec": r["pooled_oof_specificity"],
                "bal_acc": r["pooled_oof_balanced_accuracy"],
                "brier": r["pooled_oof_brier_score"],
                "tn": r["cm_tn"],
                "fp": r["cm_fp"],
                "fn": r["cm_fn"],
                "tp": r["cm_tp"],
                "ece": r["pooled_oof_ece"],
                "delta_egfr": r["delta_auroc_vs_egfr_only_lr"],
            })
        return out, "EXTERNAL_JSON_METRICS_FILE"
    return HISTORICAL_FIVE_MODEL, "EMBEDDED_HISTORICAL_PHASE9_PHASE10_SUMMARY"


def main() -> int:
    _banner("CKD AGENT LOOP — MEMBER 1 ML PIPELINE EVALUATION DEMO (READ-ONLY)")
    print("Problem   : Predict 12-month >=5% simulated eGFR decline in CKD patients")
    print("Target    : simulated_decline_5pct_12m  (research simulated outcome — NOT clinical)")
    print("Dataset   : RESEARCH_V2_TRAINING_ONLY | 21,000 rows | 7,000 synthetic patients")
    print("Landmarks : prediction_month in {0, 6, 12} (3 landmarks per patient)")
    print("Features  : 37 eligible predictors -> 42 transformed (cont__months_since_last_visit dropped)")
    print("CV Scheme : v2-sgkf5-dev-1.0 (5-fold patient-grouped StratifiedGroupKFold)")
    print("Preproc   : Train-partition-only Linear (impute+scale+OHE+VT) & Tree (impute+OHE+VT)")
    print("Models    : logistic_regression | random_forest | xgboost  (+ 2 excluded baselines)")

    _banner("1. LOCAL REPOSITORY & OPTIONAL RUNTIME RESOURCE CHECK")
    try:
        branch = subprocess.check_output(["git", "-C", str(REPO), "branch", "--show-current"], text=True, stderr=subprocess.DEVNULL).strip()
        head = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL).strip()
        print(f"Repository : branch={branch} | HEAD={head[:12]}")
    except Exception:
        print("Repository : Git metadata unavailable (portable source checkout)")

    ledger = REPO / "runtime" / "phase8" / "assignment_fit_ledger.json"
    print(f"Fit Ledger : {'LOCAL_FILE_PRESENT (106/106 CLOSED historical baseline)' if ledger.exists() else 'NOT_IN_GIT_CLONE (historical baseline: 106/106 CLOSED)'}")

    art_dir = REPO / "artifacts"
    if art_dir.exists():
        n_idx = len(list(art_dir.rglob("artifact_index.json")))
        print(f"Artifacts  : {n_idx} local index file(s) detected (NOT deserialized)")
    else:
        print("Artifacts  : NOT_IN_GIT_CLONE (18 historical local pipelines excluded from Git)")

    exp_dir = REPO / "mlruns" / "308803300337269109"
    if exp_dir.exists():
        fin = sum(1 for d in exp_dir.iterdir() if (d / "meta.yaml").exists() and "status: 3" in (d / "meta.yaml").read_text(encoding="utf-8"))
        fail = sum(1 for d in exp_dir.iterdir() if (d / "meta.yaml").exists() and "status: 4" in (d / "meta.yaml").read_text(encoding="utf-8"))
        print(f"MLflow     : ckd-agent-loop-v2-dev | {fin} FINISHED + {fail} historical FAILED")
    else:
        print("MLflow     : NOT_IN_GIT_CLONE (25 historical runs excluded from Git: 22 FINISHED + 3 FAILED)")

    rows, source_tag = _load_metrics()
    _banner(f"2. HISTORICAL POOLED OOF PERFORMANCE [{source_tag}]")
    print("NOTE: Historical Phase 9/10 results (NOT recomputed live). AUROC != classification accuracy.")
    print(f"{'Model':<16} {'Role':<10} {'AUROC':>7} {'AP':>7} {'Prec':>7} {'Rec':>7} {'F1':>7} {'Spec':>7} {'BalAcc':>7} {'Brier':>7}")
    print("-" * 92)
    for r in rows:
        prec = "   N/A " if r["prec"] is None else f"{r['prec']:7.4f}"
        print(
            f"{r['display_label']:<16} {r['role']:<10} "
            f"{r['auroc']:7.4f} {r['auprc']:7.4f} {prec} "
            f"{r['rec']:7.4f} {r['f1']:7.4f} {r['spec']:7.4f} {r['bal_acc']:7.4f} {r['brier']:7.4f}"
        )

    _banner("3. HISTORICAL POOLED CONFUSION MATRICES (THRESHOLD = 0.50)")
    print(f"{'Model':<16} {'TN':>8} {'FP':>8} {'FN':>8} {'TP':>8}   {'ECE':>7} {'Delta AUROC vs eGFR':>20}")
    print("-" * 82)
    for r in rows:
        print(
            f"{r['display_label']:<16} {r['tn']:8,d} {r['fp']:8,d} {r['fn']:8,d} {r['tp']:8,d}   "
            f"{r['ece']:7.4f} {r['delta_egfr']:+20.4f}"
        )

    _banner("4. LANDMARK AUROC (PHASE 10 REPRO, MAX_ABS_DIFF = 0.000e+00 VS M1-A20)")
    print("Logistic Regression : M0=0.7734 | M6=0.7980 | M12=0.8019")
    print("Random Forest       : M0=0.7895 | M6=0.8042 | M12=0.8061")
    print("XGBoost             : M0=0.8142 | M6=0.8229 | M12=0.8265")

    _banner("5. LIMITATIONS & GOVERNANCE")
    print("Status      : MEMBER1_LOCAL_IMPLEMENTATION_COMPLETE (zero new predictive fits)")
    print("Limitations : Simulated target; non-chronological CV; M8-64 aggregate-only repro;")
    print("              uncalibrated probabilities; NO champion selected; NOT clinically validated.")
    print("=" * 78)
    print("DEMO COMPLETE — 0 predictive fits | 0 dataset reads | 0 artifact loads | 0 mutations\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
