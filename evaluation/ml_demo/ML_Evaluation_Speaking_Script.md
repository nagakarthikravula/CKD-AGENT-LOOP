# 3-Minute Member 1 Evaluation Speaking Script

*(Target runtime: ~2 min 50 sec — launch `ML_Evaluation_Demo.py` before starting.)*

**[0:00–0:30] Problem & Dataset**
"In the CKD Agent Loop project, I built Member 1's reproducible ML pipeline to predict `simulated_decline_5pct_12m` — a simulated ≥5% eGFR decline over 12 months — across longitudinal landmarks at months 0, 6, and 12. The development dataset has 21,000 rows from 7,000 unique patients with 37 approved predictors and 25.26% positive prevalence."

**[0:30–1:05] Leakage Prevention & Architecture**
"To prevent patient leakage across landmarks, we use five-fold patient-grouped Stratified Group K-Fold (`v2-sgkf5-dev-1.0`) so all three visits for a patient stay in the same fold. Preprocessing — imputation, encoding, scaling for linear models, and variance filtering — is fit strictly on training partitions, yielding 42 transformed features. We implemented three primary algorithms: Logistic Regression, Random Forest, and XGBoost."

**[1:05–1:55] Verified Performance & Baselines**
"Because positive prevalence is only 25%, accuracy alone misleads — a Dummy Prior predicting negative every time gets 74.7% accuracy with an AUROC of 0.50. We also benchmarked a single-feature eGFR-only Logistic Regression baseline at 0.7521 AUROC. All three multivariate models beat both baselines on our pooled out-of-fold evaluation: Logistic Regression reaches 0.7913 AUROC, Random Forest reaches 0.7998 with the highest recall at 0.8089, and XGBoost reaches 0.8216 AUROC, 0.5828 Average Precision, 0.5781 F1, and the lowest Brier score at 0.1556. Note that AUROC measures ranking across thresholds, not accuracy, and no champion has been formally selected yet."

**[1:55–2:30] Governance, Artifacts & Proof of Work**
"Every predictive fit is tracked in a locked persistent ledger — currently closed at 106 out of 106 attempts with zero retries. We preserved 18 fitted pipeline artifacts — 15 CV folds and 3 full-development refits — all SHA-256 verified, mapped to 22 finished and 3 preserved failed MLflow runs. On GitHub, 101 clean files are published on `feature/1-ml-pipeline` at commit `81ed3f3` with zero datasets, binaries, or secrets, backed by 424 passing non-fitting tests, 10/10 positive controls, and 17 technical docs."

**[2:30–3:00] Integration Readiness & Limitations**
"Local Member 1 engineering is 100% complete. We built provisional Agent and Judge adapters with 21 sanitized error codes and completed a 266-field static compatibility audit against Member 3's provisional Judge contracts — finding all 18 artifact IDs and SHA-256 digests already compatible. Live cross-member integration, `DEC-14`/`DEC-15`, Shared V5, and official validation remain pending team authorizations. Finally, these are simulated research outcomes without clinical validation, calibration fitting, or production readiness."
