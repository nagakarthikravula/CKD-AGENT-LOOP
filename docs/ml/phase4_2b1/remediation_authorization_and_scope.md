# Stage 4.2.B.1 Remediation Authorization and Scope

- **Assignment**: `M1-A09-ADD-02` following provisional `FAIL_PENDING_REMEDIATION` of Stage 4.2.B (`V1`).
- **Authorized Scope**: Reproduce `M1-P4-011`..`M1-P4-018` against unmodified `V1`, implement focused fixes, build separately tagged image `ckd-m1-dev-runtime:stage4_2b1` (`sha256:ea1de01dc53db6c8097ed85da1579229096713bd4e8a197689714491f944f817`), run synthetic isolation & regression suites, and package `M1_Phase4_2B_Isolation_Review_V2.zip`.
- **Remains Unauthorized**: Actual `train.csv` access, `validation.csv` / optional-target access, Stage 4.2.C self-acceptance, Stage 4.2.D, Phase 5, model training, MLflow activation, Git commit/push.
