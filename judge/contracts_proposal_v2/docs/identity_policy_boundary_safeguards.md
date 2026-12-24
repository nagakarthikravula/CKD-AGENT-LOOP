# Identity Policy Boundary Safeguards (Provisional Proposal V2)

## 1. M3-ID-001 Reproduction Summary

Before applying M3-DEV-004 hardening, a corrupted `InitialCampaignExecutionIdentity` instance created via `model_construct(..., attempt=3)` was tested across all six general identity boundaries:

1. `CandidateExecutionIdentity.model_validate(corrupted)` — **ACCEPTED** as `CandidateExecutionIdentity(attempt=3)` (subclass restriction `<= 2` discarded).
2. Wrapper declaring `identity: CandidateExecutionIdentity` — **ACCEPTED** and widened to `CandidateExecutionIdentity(attempt=3)`.
3. `CandidateArtifactReference(identity=corrupted, artifact_uri=".../attempt_003/pipeline.joblib", ...)` — **ACCEPTED** and widened to `CandidateExecutionIdentity(attempt=3)`.
4. `CandidateArtifactReference.model_validate({...})` — **ACCEPTED** and widened to `CandidateExecutionIdentity(attempt=3)`.
5. JSON serialization (`corrupted.model_dump_json()`) — emitted untyped JSON `{"campaign_id":"campaign-001","run_id":"run-001","experiment_id":"experiment-001","attempt":3}`; `CandidateExecutionIdentity.model_validate_json(...)` accepted it, whereas `InitialCampaignExecutionIdentity.model_validate_json(...)` rejected `attempt=3`.
6. `validate_artifact_identity_binding(general_expected, ref_with_corrupted)` — **ACCEPTED** because `CandidateArtifactReference` widened `corrupted` to `CandidateExecutionIdentity(attempt=3)`.
7. Additionally, `canonical_artifact_uri(corrupted)` generated `"campaign-001/experiment-001/attempt_003/pipeline.joblib"` without revalidating the input identity.

**Confirmed root cause:** Under Pydantic V2 parent-type validation (`CandidateExecutionIdentity.model_validate` or fields annotated `CandidateExecutionIdentity`), `revalidate_instances="always"` validates fields against the parent schema (`AttemptNumber: 1..10000`) rather than preserving the runtime subclass schema (`InitialCampaignAttempt: 1..2`), and `mode="before"` model validators do not intercept already-instantiated `BaseModel` inputs during parent-type revalidation.

---

## 2. Implemented Boundary Safeguards

### 2.1 Subclass Widening Guard (`mode="wrap"`)
- `CandidateExecutionIdentity` defines `_prevent_unsafe_subclass_widening` (`@model_validator(mode="wrap")`): when validating at `cls is CandidateExecutionIdentity` and `isinstance(data, InitialCampaignExecutionIdentity)`, it explicitly runs `InitialCampaignExecutionIdentity.model_validate(data)` before invoking `handler(data)`.
- `CandidateArtifactReference` defines `_prevent_unsafe_reference_widening` (`@model_validator(mode="wrap")`): when validating at `cls is CandidateArtifactReference` and `isinstance(data, InitialCampaignArtifactReference)`, it explicitly runs `InitialCampaignArtifactReference.model_validate(data)` before invoking `handler(data)`.
- Guarding with `cls is Parent` prevents recursion into subclasses while rejecting corrupted specialized instances across all general boundaries.

### 2.2 Explicit Initial Campaign Artifact Reference & Binding Helper
- [`InitialCampaignArtifactReference`](../contracts/artifact.py) specializes `CandidateArtifactReference` with `identity: InitialCampaignExecutionIdentity` and accepts validated general `CandidateArtifactReference` / `CandidateExecutionIdentity` objects only if they satisfy initial campaign bounds (`attempt` in `1..2`).
- [`validate_initial_campaign_artifact_binding`](../contracts/artifact.py) enforces:
  1. Runtime type checks (`CandidateExecutionIdentity` and `CandidateArtifactReference`).
  2. Explicit revalidation of `expected_identity` under `InitialCampaignExecutionIdentity`.
  3. Explicit revalidation of `artifact_reference` under `InitialCampaignArtifactReference`.
  4. Exact `campaign_id`, `run_id`, `experiment_id`, and `attempt` matching plus canonical path verification with static non-leaking mismatch messages.

### 2.3 Validated Canonical Path Helper
- Internal `_format_canonical_artifact_uri(identity)` formats paths only for already-validated model state inside `@model_validator(mode="after")`, avoiding circular validation.
- Public `canonical_artifact_uri(identity)` verifies `isinstance(identity, CandidateExecutionIdentity)` and explicitly revalidates `identity` (preserving `InitialCampaignExecutionIdentity` bounds when applicable) before formatting.

---

## 3. General vs. Initial Campaign Semantics & Trusted Policy Selection

- **General contexts** (`CandidateExecutionIdentity`, `CandidateArtifactReference`, `validate_artifact_identity_binding`) continue to allow attempts `1..10000`.
- **Initial campaign contexts** (`InitialCampaignExecutionIdentity`, `InitialCampaignArtifactReference`, `validate_initial_campaign_artifact_binding`) strictly enforce attempts `1..2` (M1-V3-002).
- **Trusted campaign policy selection:** Model class selection by an untrusted caller or payload is **insufficient** as a security boundary. JSON payloads carry no Python class tags (`type-erasure`), so a serialized `CandidateArtifactReference` with `attempt=3` is indistinguishable in JSON from any other payload. Therefore, the **trusted application boundary** must select `InitialCampaignArtifactReference` and `validate_initial_campaign_artifact_binding` using **trusted campaign configuration** (to be integrated in a future runtime/registry step, not implemented here).

---

## 4. Remaining Limitations & Pending V4 Compatibility

- **Valid-instance type erasure:** When a *valid* `InitialCampaignExecutionIdentity` (`attempt=1` or `2`) passes through a field typed `CandidateExecutionIdentity` (or JSON serialization), its Python runtime class becomes `CandidateExecutionIdentity` (or untyped JSON). Subsequent boundaries that require initial-campaign enforcement must validate explicitly against `InitialCampaignExecutionIdentity` / `InitialCampaignArtifactReference`.
- **Pydantic bypass primitives:** `model_construct` and unvalidated `model_copy(update=...)` still construct unvalidated instances in Python memory until those instances cross a `model_validate` or binding-helper boundary.
- **Pending V4 compatibility:** Field names, canonical directory layout, and legacy mixed-case identifier handling remain provisional until authoritative V4 shared-contract source inspection is completed.
