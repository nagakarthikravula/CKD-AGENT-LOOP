# Sanitized Output Boundary (`M1-A09-B03`)

Function: [`parse_and_validate_collector_output`](file:///E:/CKD_AGENT_LOOP/ml/runtime_boundary.py#L299-L350).

- Rejects any non-empty `stderr` (`DATA_CONTEXT_INVALID`).
- Caps stdout payload to `65536` bytes (`DATA_SOURCE_TOO_LARGE`).
- Parses strictly single JSON object with custom `object_pairs_hook` rejecting duplicate keys (`DATA_CSV_INVALID`), control characters (`DATA_CONTEXT_INVALID`), non-finite numbers (`NaN`/`Infinity` -> `DATA_NONFINITE_VALUE`), prohibited nested keys (`patient_id`, `landmark_id`, `raw_row`, `raw_record`, `feature_matrix`, `preimage`, `raw_bytes` -> `DATA_LEAKAGE_DETECTED`), and unallowlisted top-level keys (`DATA_SCHEMA_MISMATCH`).
- Enforces semantic consistency: `status="PASS"` requires every sub-check (`passed=True`) and `actual_v2_fingerprint_status == "NOT_ESTABLISHED"`.
- **Covert-Channel Limitation**: Bounded JSON telemetry cannot rule out a rogue container encoding low-rate side-channel bits into permitted aggregate counters or exit timing; code integrity therefore relies on immutable manifest-verified image digest and read-only `/app`.
