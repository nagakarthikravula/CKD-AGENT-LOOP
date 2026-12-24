# ML Evaluation Quick Start

## Launch Command (Read-Only, ~1 second, Zero Risk)
```powershell
python -B evaluation/ml_demo/ML_Evaluation_Demo.py
```

## Optional Safe Verification Command (Only If Evaluators Ask to See Live Guards, ~1 second)
```powershell
python -B <repository-root>\scripts\run_phase12_nonfitting_tests.py --phase13-focused
```
*(Runs `10` tests, `10/10` positive controls, `8/8` fail-closed exit-status checks, `0` predictive fits, `0` dataset reads.)*

## What NOT to Run During Evaluation
- Do **not** run unrestricted `pytest`.
- Do **not** open `data/datasets/train.csv` or `validation.csv`.
- Do **not** run predictive training (ledger is **`106 / 106 CLOSED`**).
- Do **not** load `.joblib` binaries.

## If Live Command Fails (Fallback)
Present [ML_Performance_Summary.md](ML_Performance_Summary.md) and [ML_Architecture_Summary.md](ML_Architecture_Summary.md) directly — all numbers are pre-verified from accepted Phase 9/10 evidence.
