# FINAL USER GUIDE

1. **Sign In**: Open `http://127.0.0.1:5173` and sign in as Administrator or approved Clinical Staff.
2. **Admin Portal**: View **Published Research Model** availability separately from **Approved Clinical Model** (`Unavailable`), manage staff requests, staff accounts, and audit logs.
3. **Clinical Staff Workflow**:
   - Register or open an active synthetic patient (`Patients` -> `New Patient` or `View`).
   - Record clinical observations (`Record Observations` modal or Step 2 of registration) with automatic unit conversion.
   - Review longitudinal trends (`Health Trends`) and worklist (`Worklist`).
   - Create, validate, and submit an assessment (`New Assessment`).
   - On `Assessment Detail`, review **Synthetic Research Inference (Published Model)** readiness, click **Generate Research Prediction**, inspect Gradient Boosting and Logistic Regression probabilities, refresh safely (persisted in `research_predictions`), and click **Generate PDF Report** to preview/download the PDF.
4. **Profile & Settings**: Update display name, operational preferences, or change password (revokes active sessions).
