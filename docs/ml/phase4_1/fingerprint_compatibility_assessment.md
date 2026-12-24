# Fingerprint Compatibility Assessment (`m1-dataset-fingerprint-v1`)

- **Protocol Status**: `PRESERVED_UNCHANGED` (`m1-dataset-fingerprint-v1`).
- **Preimage Compatibility**: Byte-for-byte identical canonical preimage (`CKD_CANONICAL_DATASET_V1`), field ordering (`ORDERED_V2_PREDICTORS`), canonical sorting (`canonical_landmark_id_asc`), binary64 `>d` encoding with `-0.0 -> +0.0` normalization, and int64 `>q` / binary `B` / string `S` / null `N` tags.
- **Hardening Additions**: Out-of-range int64 / overflow float values now fail cleanly with `DataPipelineError` prior to `struct.pack`, and `encode_canonical_str` validates strict UTF-8 & uint32 length bounds without changing valid canonical digests.
- **Golden Vector Verification**: Existing 1-patient golden vector in `test_synthetic_golden_vector_reproduces_independently` and 4-patient CLI synthetic digest (`648eb2706dc89dceda0deaf0fd35ad982483b6c1e5c608d029b2d1c6e3bae9f9`) remain unchanged.
- **Actual V2 Fingerprint Status**: `NOT_ESTABLISHED` until Phase 4.2 isolated execution.
