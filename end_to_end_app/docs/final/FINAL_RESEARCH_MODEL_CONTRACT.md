# FINAL RESEARCH MODEL CONTRACT

- **Source:** `origin/gh-pages @ 4b6c2c9dcd45dacc366e111d80080a814b0ec13a`
- **Bundle:** `backend/app/research_model/model_bundle.json`
- **SHA-256:** `3bbb3e014c32760deb9cfe18b405c77d9f201d46daf201285ea02fffd01a4102`
- **Target:** `simulated_decline_5pct_12m` (12-month horizon)
- **Feature Dictionary:** `backend/app/research_model/published_model_feature_dictionary.json` (23 ordered features: 14 demographic/clinical measurements, `serum_creatinine_mg_dl`, `urine_albumin_ug_ml`, `urine_creatinine_mg_dl`, `egfr_ml_min_1_73m2` via CKD-EPI 2021, `uacr_mg_g`, `kidney_marker_abnormal`, `month` in `{0, 6, 12}`, `egfr_change_from_baseline`, `egfr_decline_pct`).
- **Golden Verification Parity (`< 1e-12`):**
  - `SYN_003256`: GBDT `0.06007854069757884`, LR `0.06394809720213236`
  - `SYN_007221`: GBDT `0.46028416520229176`, LR `0.4529352036151604`
  - `SYN_006021`: GBDT `0.6792710970620074`, LR `0.5846250628336502`
  - `SYN_002330`: GBDT `0.8394720295671901`, LR `0.8648221504962332`
- **Unauthenticated Artifact:** `pipeline.joblib` (`c069b651d67fc26ab7a4a1670503d6c3e117c6e8a26770b5f58a1447df8e7b79`) remains unloaded and blocked.
