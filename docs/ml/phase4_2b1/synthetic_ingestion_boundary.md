# Synthetic Ingestion Boundary (`M1-P4-013`)

- Arbitrary-path `execute_restricted_synthetic_snapshot_ingestion()` now unconditionally fails closed with `DATA_ACCESS_DENIED` BEFORE calling `os.open()`.
- Separated pure byte verification core (`ingest_verified_synthetic_bytes`) for host unit tests from fixed-constant container ingestion (`execute_fixed_container_synthetic_ingestion`), which reads ONLY `/workspace/input/synthetic_train.csv`.
- Verified synthetic fingerprint preserved (`2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600` for 3-patient fixture and `648eb2706dc89dceda0deaf0fd35ad982483b6c1e5c608d029b2d1c6e3bae9f9` for 4-patient fixture); `actual_v2_fingerprint_status` remains `NOT_ESTABLISHED`.
