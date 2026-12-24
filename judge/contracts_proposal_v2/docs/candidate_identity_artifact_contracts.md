# Candidate Identity and Artifact Reference Contracts (Provisional Proposal V2)

## 1. Provisional Proposal Status
All schemas in [`contracts/identity.py`](../contracts/identity.py) and [`contracts/artifact.py`](../contracts/artifact.py) are **isolated Judge proposal types** created for Phase 2 — Step 2.5.2. Their field names, serialization, and path layouts have **not** been verified against the authoritative V4 shared-contract source and must not be represented as authoritative shared V4 schemas.

---

## 2. Identity Contract Field Definitions

### `LogicalExperimentIdentity`
| Field | Type | Constraint Summary |
| :--- | :--- | :--- |
| `campaign_id` | `PortableId` | Strict `str`, `1..64` chars, `^[a-z0-9][a-z0-9_-]*$`, non-reserved Windows name |
| `experiment_id` | `PortableId` | Strict `str`, `1..64` chars, `^[a-z0-9][a-z0-9_-]*$`, non-reserved Windows name |

### `CandidateExecutionIdentity`
| Field | Type | Constraint Summary |
| :--- | :--- | :--- |
| `campaign_id` | `PortableId` | Campaign identifier |
| `run_id` | `PortableId` | Execution session / run lineage identifier |
| `experiment_id` | `PortableId` | Experiment identifier |
| `attempt` | `AttemptNumber` | Strict `int` in `[1, 10000]` |

### `InitialCampaignExecutionIdentity`
Strict subclass of `CandidateExecutionIdentity` overriding `attempt` to `InitialCampaignAttempt` (`1..2`).

---

## 3. Logical and Execution Identity Semantics
- **Canonical logical experiment key:** `logical_key() -> (campaign_id, experiment_id)`
- **Canonical execution key:** `execution_key() -> (campaign_id, experiment_id, attempt)`
- Two executions with the same `(campaign_id, experiment_id)` share the same logical experiment regardless of `attempt` or `run_id`.
- Different `attempt` numbers under the same `(campaign_id, experiment_id)` produce distinct execution keys.

---

## 4. `run_id` Lineage Semantics
- `run_id` records the execution session that produced or evaluated an attempt and remains part of audit/lineage evidence.
- A changed `run_id` does **not** create a new logical experiment and does **not** reset `attempt` in `execution_key()`.
- Accordingly, `run_id` is excluded from `logical_key()` and `execution_key()`, while exact artifact lineage binding (`validate_artifact_identity_binding`) still enforces equality on `run_id`.

---

## 5. General and Initial Campaign Attempt Restrictions
- `CandidateExecutionIdentity` uses `AttemptNumber` (`1..10000`).
- `InitialCampaignExecutionIdentity` uses `InitialCampaignAttempt` (`1..2`), enforcing M1-V3-002 (non-relaxable initial campaign attempt maximum of 2).
- The broader `AttemptNumber` range must never be used to relax initial campaign contexts.

---

## 6. Removal of Independent `trial_id`
- Neither `LogicalExperimentIdentity`, `CandidateExecutionIdentity`, nor `InitialCampaignExecutionIdentity` defines an independent `trial_id`.
- `extra="forbid"` ensures any payload attempting to pass `trial_id` is rejected with `ValidationError`.

---

## 7. Artifact Reference Field Definitions (`CandidateArtifactReference`)
| Field | Type | Purpose |
| :--- | :--- | :--- |
| `identity` | `CandidateExecutionIdentity` | Embedded execution identity |
| `artifact_id` | `PortableId` | Provisional Judge-local artifact identifier |
| `artifact_uri` | `ArtifactRelativePath` | Canonical relative POSIX artifact path |
| `artifact_sha256` | `Sha256Hex` | Expected 64-char lowercase hex SHA-256 of the artifact |
| `provenance_sha256` | `Sha256Hex` | Expected 64-char lowercase hex SHA-256 of provenance |
| `split_manifest_id` | `Sha256Hex` | Canonical 64-char lowercase hex SHA-256 split manifest ID (M1-V3-004) |

These fields represent reference and binding metadata only; they do **not** replace Member 1's `CandidateResult` or `ArtifactProvenance` contracts and deliberately omit `cv_metrics`, `fold_metrics`, `cv_summary`, and training metadata.

---

## 8. Canonical Artifact Path Proposal
Proposed Judge-local layout (interpreted from reported D04 structure, pending V4 source verification):
```text
<campaign_id>/<experiment_id>/attempt_<NNN>/pipeline.joblib
```
- `attempt_<NNN>` uses `f"attempt_{attempt:03d}"` (e.g., `attempt_001`, `attempt_002`, `attempt_999`, `attempt_1000`, `attempt_10000`).
- `artifact_uri` must equal `canonical_artifact_uri(identity)` exactly; mismatches are rejected rather than normalized or rewritten.
- Lexical validation rejects absolute Windows/POSIX paths, drive-relative paths, UNC paths, backslashes, `.` and `..` segments, repeated `//`, URI schemes, `?`/`#`/`%`, whitespace, control/null bytes, trailing slashes, and noncanonical filenames or attempt widths.

---

## 9. SHA-256 Validation Semantics
- `artifact_sha256`, `provenance_sha256`, and `split_manifest_id` all enforce `Sha256Hex` (`^[a-f0-9]{64}$`).
- Descriptive split manifest names (e.g., `split-manifest-v2`, `development-folds-001`, `sha256:abc123`) are rejected.
- No artificial inequality constraint is imposed among the three digest fields.

### Explicit Boundary Between Guarantees
- **Lexical validation:** Enforced here on `PortableId`, `ArtifactRelativePath`, and `Sha256Hex` strings.
- **Content integrity:** **Not** verified here; checking actual bytes against `artifact_sha256`, `provenance_sha256`, and `split_manifest_id` belongs to the future trusted verifier.
- **Trusted provenance:** **Not** established here; requires Member 1 provenance verification and Judge authorization policy checks.
- **Actual filesystem security:** **Not** provided by lexical path rules alone; symlink/junction/Windows reparse-point defenses and TOCTOU race-condition protections belong to the future trusted artifact verifier.

---

## 10. Identity-Binding Requirements
`validate_artifact_identity_binding(expected_identity, artifact_reference)`:
1. Checks runtime types (`CandidateExecutionIdentity` and `CandidateArtifactReference`).
2. Explicitly revalidates both objects (`InitialCampaignExecutionIdentity.model_validate` when applicable, `CandidateExecutionIdentity.model_validate`, and `CandidateArtifactReference.model_validate`).
3. Compares `campaign_id`, `run_id`, `experiment_id`, and `attempt`.
4. Verifies `artifact_reference.artifact_uri == canonical_artifact_uri(artifact_reference.identity)`.
5. Raises `ArtifactIdentityBindingError` (a `ValueError` subclass) with static non-leaking mismatch labels.

---

## 11. Synthetic Examples
```python
identity = CandidateExecutionIdentity(
    campaign_id="campaign-001",
    run_id="run-001",
    experiment_id="experiment-001",
    attempt=1,
)

artifact_ref = CandidateArtifactReference(
    identity=identity,
    artifact_id="artifact-001",
    artifact_uri="campaign-001/experiment-001/attempt_001/pipeline.joblib",
    artifact_sha256="a" * 64,
    provenance_sha256="b" * 64,
    split_manifest_id="c" * 64,
)
```

---

## 12. Boundary Revalidation Requirements
- `StrictContract` configures `revalidate_instances="always"`, `frozen=True`, `strict=True`, `extra="forbid"`, and `validate_default=True`.
- `model_construct` and unvalidated `model_copy(update=...)` must never be used on untrusted inputs; any copied or deserialized instance must pass through `model_validate` or `validate_artifact_identity_binding`.
- Pydantic JSON round-trip tests confirm `model_dump_json()` / `model_validate_json()` interoperability, but **canonical hashing serialization remains pending shared-contract coordination**.

---

## 13. Implemented Safeguards
- Canonical `(campaign_id, experiment_id)` and `(campaign_id, experiment_id, attempt)` keys with `run_id` preserved in lineage and excluded from canonical keys.
- Non-relaxable `[1, 2]` attempt restriction on `InitialCampaignExecutionIdentity`.
- Strict rejection of `trial_id` and unknown fields.
- Exact lexical + identity-derived path matching for `artifact_uri`.
- Strict 64-char lowercase hex validation for all three digest fields.
- Explicit revalidation and static mismatch messages in `validate_artifact_identity_binding`.

---

## 14. Remaining Runtime Safeguards
- Runtime case-insensitive uniqueness registry for identifiers on Windows NTFS (D06).
- Trusted artifact filesystem verifier (no symlinks/reparse points, O_NOFOLLOW/handle pinning, byte-level SHA-256 verification).
- Split manifest cryptographic verification (M1-V3-004).
- Public `StructuredError` sanitization layer stripping raw values from Pydantic `ValidationError` payloads (D10).
- Canonical serialization format for deterministic hashing.

---

## 15. Pending V4 Compatibility Questions
- Exact V4 field names for candidate identity, run lineage, artifact references, and split manifest IDs.
- Handling of legacy mixed-case V4 identifiers via an explicit compatibility adapter without silent normalization.
- Confirmation of D04 relative artifact directory conventions across campaigns and attempts.

---

## 16. Member Ownership Boundaries
- **Member 1 (ML Pipeline Engineer):** Owns ML training, candidate artifact publication (`pipeline.joblib`), `CandidateResult`, `ArtifactProvenance`, and training provenance generation.
- **Member 2 (Autonomous Agent Engineer):** Owns authoritative shared schemas and Agent orchestration.
- **Member 3 (Independent Judge Engineer):** Owns independent Judge contracts, evaluation policy, authorization, artifact verification, and restricted dataset isolation.
