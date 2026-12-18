# DatasetContext Integrity (`M1-P4-005`)

## Elimination of Static Bypass Token

Removed `_validated_construction_token = "PHASE4_VALIDATED_CONTEXT"` from `ml/data_context.py::DatasetContext`.

## Full Invariant Enforcement (`verify_integrity()`)

- Schema versions (`V2`, `2.0`, `full_v2`), target schema identity, protocol version (`m1-dataset-fingerprint-v1`), `partition_identity == "train"`.
- Exact ordered 37 V2 predictors and zero metadata/target leakage.
- Row count and pandas `Index` alignment across `_X`, `_y`, `_groups`, `_metadata`.
- Strict ascending `canonical_landmark_id_asc` order, unique `landmark_id`, strict string equality between `groups` and `patient_id` (no silent coercion), unique `(patient_id, prediction_month)`.
- Domain value verification (`sex`, binary indicators `{0,1}` no bool, `visit_count >= 0`, `y in {0,1}`, finite floats, non-nullable floats free of NaNs).
- Canonical fingerprint recomputation (`compute_canonical_digest_from_frames`).
- `DatasetValidationReport` parity (row/patient/target counts, `PASS` status, provenance flags) and strict synthetic vs. actual V2 provenance bounds.

## Mutation Strategy

- Internal storage `_X`, `_y`, `_groups`, `_metadata`, `_validation_report` are deep-copied on construction (`object.__setattr__` inside frozen dataclass `__init__`).
- Public accessors (`X`, `y`, `groups`, `metadata`, `validation_report`) revalidate integrity and return fresh deep copies.
- Threat model note: Prevents accidental/API-level mutation and stale-fingerprint usage; not a defense against privileged same-process memory tampering via `object.__setattr__`.
