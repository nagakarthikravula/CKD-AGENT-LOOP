# APP-PRE6-002 Release Verification Boundary Design

**Implementation:** `backend/app/services/inference_boundary.py::verify_provisional_release_metadata`

## 12 Mandatory Verification Categories

1. `model_identity`
2. `artifact_identity`
3. `manifest_identity`
4. `trusted_artifact_origin`
5. `artifact_integrity` (SHA-256)
6. `release_authorization` (Member 3 Judge gate)
7. `preprocessing_correspondence`
8. `feature_schema_compatibility`
9. `runtime_compatibility`
10. `authorized_artifact_loading`
11. `release_limitations`
12. `revocation_or_unavailability`

**Fail-Closed Invariant:** A checksum match (`artifact_sha256`) alone **never** authorizes model loading or inference (`is_authorized=False`). Any missing, incompatible, unapproved, or revoked metadata returns `NOT_AUTHORIZED`, `INCOMPATIBLE`, `UNAVAILABLE`, or `REVOKED`.
