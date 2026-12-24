# Trusted Synthetic Ingestion Implementation (`M1-A09-B07`)

Function: [`execute_restricted_synthetic_snapshot_ingestion`](file:///E:/CKD_AGENT_LOOP/ml/runtime_boundary.py#L353-L433).

- Opens single mounted `/workspace/input/synthetic_train.csv` with `os.O_RDONLY | O_NOFOLLOW`, validates `S_ISREG` and bounded read size (`<= 64 MiB`), checks before/after `os.fstat` size and `mtime_ns` (`TOCTOU` defense -> `DATA_SOURCE_CHANGED`), verifies SHA-256 against caller-pinned expected digest (`DATA_SOURCE_IDENTITY_MISMATCH` on mismatch), validates schemas under `/workspace/data/schema` against `configs/ml/development.yaml`, parses strict V2 schema with `mean_hba1c` (rejecting `mean_hba1c_pct`), and computes `canonical_dataset_fingerprint`.
- **Stage 4.2.B Execution Result**:
  - Rows: `9` | Patients: `3` | Features: `37`
  - `source_category`: `SYNTHETIC_FIXTURE`
  - `production_lineage_eligible`: `False`
  - `actual_v2_fingerprint_status`: `NOT_ESTABLISHED`
  - `synthetic_canonical_fingerprint`: `2abf760eb7a4c7b2c3407f5e82015a513c49ab5c8c706523364738a9fd83d600`
