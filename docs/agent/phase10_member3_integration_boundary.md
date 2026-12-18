# Phase 10 Member 3 Integration Boundary

## 1. Purpose

Phase 10 separates Member 2's selection orchestration and deterministic tie-breaking from Member 3's independent empirical validation policy by interposing a typed adapter boundary in `agent/selection/models.py`:

```python
@runtime_checkable
class ValidationFeedbackAdapter(Protocol):
    def normalize(self, feedback: SyntheticValidationFeedback) -> NormalizedValidationEvidence:
        ...
```

## 2. Boundary Guarantees

1. **Zero changes to shared V4 contracts**: `shared/schemas.py` (`schema_version = 1.0.0`, SHA-256 `6f63dd3eef4cd694f79614033c842f427f22dd2555275482ce37602468c99`) is completely unmodified.
2. **Isolates Member 3 policy evolution**: Candidate ranking (`rank_eligible_candidates`) depends only on verified development metrics (`SelectionMetricEvidence`) and `NormalizedValidationEvidence`, never on Member 3 acceptance thresholds or holdout distributions.
3. **Preserves Judge veto authority**: Eligibility (`evaluate_candidate_eligibility`) never overrides `FAIL`, `INCONCLUSIVE`, `FAILED`, `REJECTED`, or `INTERRUPTED` feedback even when a candidate achieves higher development OOF AUROC.
4. **Pending production integration items**:
   - Replace `SyntheticValidationFeedback` / `SyntheticFeedbackAdapter` once Member 1 and Member 3 freeze authoritative V5 Judge feedback and authorization contracts.
   - Bind cryptographic producer signatures / authenticated runtime envelopes (current SHA-256 self-digests verify structural integrity only).
   - Coordinate Case-Insensitive Windows identifier guarantees on Member 1's trusted artifact directory creation (carried forward from V4 `AUDIT-006`).
   - Connect Phase 11 final evaluation request handoff **after** Member 3 implements explicit operator/Judge final evaluation authorization.
