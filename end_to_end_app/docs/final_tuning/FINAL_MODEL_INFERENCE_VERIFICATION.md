# FINAL MODEL INFERENCE VERIFICATION

- **Primary Model:** `GradientBoostingClassifier (55 trees, published POC)` (`PRIMARY_RESEARCH_MODEL_KEY = "gradient_boosting"`).
- **Bundle SHA-256:** `3bbb3e014c32760deb9cfe18b405c77d9f201d46daf201285ea02fffd01a4102`.
- **Golden Parity (`< 1e-12`):** `SYN_003256` (`6.01%`, Low Risk), `SYN_007221` (`46.03%`, Moderate Risk), `SYN_006021` (`67.93%`, Moderate Risk), `SYN_002330` (`83.95%`, High Risk).
- **Boundary & Invalid Checks (`test_final_42_risk_boundaries_and_invalid_probabilities`):** `0.00`, `0.299999`, `0.30`, `0.699999`, `0.70`, `1.00` passed; `-0.01`, `1.01`, `NaN`, `Inf`, `-Inf`, `None`, `True` rejected.
