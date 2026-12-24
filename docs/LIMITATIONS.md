# CKD Agentic AI — Limitations and Future Scope

## 1. Proof of Concept Scope

This project is a data engineering Proof of Concept designed to demonstrate synthetic healthcare data generation and preparation for machine learning experimentation.

It is not a clinically validated medical device or production-ready healthcare system.

## 2. Cross-Sectional Data Limitation

NHANES provides cross-sectional observations rather than repeated longitudinal kidney measurements for the same patients.

The abnormal kidney marker indicator does not establish the persistence of abnormalities required for a confirmed CKD diagnosis.

## 3. Longitudinal Simulation Limitation

The generated patient trajectories are based on Monte Carlo simulation and assumed progression coefficients.

Real patient progression, treatment effects and clinical outcomes have not been independently validated.

CRIC-based progression calibration remains future work.

## 4. Gaussian Copula Limitations

The Gaussian Copula model captures statistical dependencies through a latent Gaussian correlation structure.

It may not fully preserve nonlinear relationships, extreme clinical values, complex categorical dependencies or rare disease patterns.

## 5. Complete-Case Selection Bias

The synthetic generator was fitted using 4,905 complete training records.

Excluding incomplete observations may alter the representation of demographic groups and abnormal kidney marker prevalence.

Future work should investigate appropriate missing-data modelling.

## 6. Class Imbalance

The original twelve-month 20% eGFR decline target contains only three positive observations across 30,000 eligible records.

This is insufficient for reliable classification training and evaluation.

Alternative experimental thresholds were introduced without modifying the underlying measurements.

These thresholds have not been clinically validated.

## 7. Privacy Limitations

No exact matches were observed against the complete training profiles used for fitting.

Nearest-neighbor distance screening was also performed.

However, these checks do not establish anonymity or differential privacy.

Formal privacy auditing is required before unrestricted external distribution.

The empirical marginal model artifact contains training-derived values and should not be distributed without appropriate review.

## 8. Machine Learning Utility

The reported 98.21% KS-based similarity measures statistical distribution similarity.

It does not represent classification accuracy, clinical accuracy or predictive performance.

Downstream machine learning utility must be evaluated separately.

## 9. Clinical Validation

Clinical codebook verification and independent medical expert review have not been completed.

Observed feature ranges and simulation bounds must not be interpreted as clinically approved reference ranges.

## 10. Generalizability

NHANES represents a United States survey population.

The current cohort is not established as representative of the Indian population or other healthcare settings.

The reported abnormal kidney marker proportions are unweighted cohort statistics, not population prevalence estimates.

## 11. Evaluation Limitations

Synthetic training, validation and testing datasets originate from the same fitted generator.

Their evaluation cannot establish performance on independent real-world patient populations.

Alternative target readiness was assessed using synthetic partition label counts. Fresh independent evaluation is required for confirmatory performance claims.

## 12. Production Readiness

Production-level orchestration, continuous monitoring, deployment infrastructure and automated recovery are outside the current POC scope.

The implementation uses modular Python scripts and reproducible execution instructions.

## 13. Future Enhancements

- Official clinical codebook verification.
- Real longitudinal data acquisition.
- CRIC-based progression calibration.
- Clinical expert validation.
- Improved missing-data modelling.
- Rare-event generation and evaluation.
- Formal privacy assessment.
- Real-world machine learning utility evaluation.
- External population validation.
- Integration with the CKD Agentic AI system.
- Production orchestration if required.

## 14. Conclusion

The current implementation demonstrates the technical feasibility of statistically grounded synthetic healthcare data generation.

Further clinical, privacy and predictive validation is necessary before real-world healthcare use.