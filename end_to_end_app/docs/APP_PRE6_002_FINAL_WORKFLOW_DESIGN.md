# APP-PRE6-002 Final Integrated Workflow Design (Proposed — Not Yet Active)

## 1. End-to-End Assessment & Progression Research Workflow

```mermaid
flowchart LR
    Reg["1. Patient Registration & History"] --> Obs["2. Dated Clinical Observations (UTC/IST)"]
    Obs --> Cutoff["3. New Assessment & Cutoff Selection"]
    Cutoff --> Elig["4. Input & History Eligibility Check"]
    Elig -->|"Authorized & Model Released"| Inf["5. Isolated Inference Service (simulated_decline_5pct_12m)"]
    Elig -->|"Unavailable / Undetermined"| FailClosed["Fail-Closed Notice (No Prediction)"]
    Inf --> Persist["6. Persist Prediction + Explanation + PDF Report"]
```

## 2. Result Presentation Rules (Non-Negotiable)

- Display target explicitly as **`simulated_decline_5pct_12m`** (12-month simulated eGFR >=5% decline research probability), **never** as CKD diagnosis, CKD stage, or clinically validated deterioration probability.
- Do **not** invent Low/Medium/High risk thresholds unless authorized by Member 3 / clinical governance.
- Do **not** display development AUROC (`0.821626`) as per-patient prediction confidence.
- Include `model_version`, `prediction_cutoff_at`, `created_at` (IST), and `SYNTHETIC RESEARCH PROTOTYPE — NOT FOR CLINICAL USE` banner on Assessment Results and PDF Reports.
