# CKD-AGENT-LOOP — Live Working Model Demo

Interactive zero-backend POC web demo prepared by **Team Vector (Raghu Engineering College)** for the **Virtusa Jatayu Season 6 — Stage 2 Final Evaluation**.

- **GitHub Repository:** https://github.com/nagakarthikravula/CKD-AGENT-LOOP
- **Live Hosting:** Enable **GitHub Pages** (`Settings → Pages → Branch: gh-pages → / (root) → Save`) to serve permanently at:
  `https://nagakarthikravula.github.io/CKD-AGENT-LOOP/`

## Included Interactive Modules
1. **Live Prediction Lab:** Real in-browser inference (`Gradient Boosting` 55 trees + `Logistic Regression`) trained on `phase_09b/simulated_decline_5pct_12m/train.csv` with exact scikit-learn parity (`LR diff 2.22e-16`, `GBDT diff 6.62e-08`), live CKD-EPI 2021 eGFR & UACR computation, 4 held-out `test.csv` presets, threshold slider, and per-feature log-odds contributions.
2. **Autonomous Agent Loop Simulator:** Step-by-step playback mirroring `configs/agent_config.yaml` (budget caps, canonical signature deduplication, 10-level conservative feedback policy, SQLite sidecar audit log, champion freeze, exit code `0`).
3. **Independent Judge Verifier:** Live `M3-A17.1` canonical path validator (blocks traversal, Windows ADS, reserved names, percent-encoding), Web-Crypto SHA-256 verifier, and 14-field privacy allowlist sanitizer.
4. **Benchmarks & Governance:** Member 1 verified Phase 9/10 pooled OOF results, interactive confusion matrix viewer (historical + live test), global GBDT feature importances, and open governance gates.
5. **Architecture & Branches:** Links to all 5 active feature branches (`feature/0-data-engineering`, `feature/1-ml-pipeline`, `feature/2-agent-loop`, `feature/3-judge`, `feature/post-judge-app`).

## Run Locally
Double-click `START_DEMO.bat` or run:
```bash
python -m http.server 8787 --bind 127.0.0.1
```

> **Disclaimer:** Synthetic-data research POC only. Separate from Member 1's closed `106/106` Phase 8 fit ledger. NOT clinically validated for medical diagnosis or treatment decisions.
