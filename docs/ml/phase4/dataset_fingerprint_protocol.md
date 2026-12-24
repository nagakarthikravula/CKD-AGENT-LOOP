# Phase 4 Canonical Dataset Fingerprint Protocol (`m1-dataset-fingerprint-v1`)

> **Status**: Provisional Member 1 protocol (`m1-dataset-fingerprint-v1`). Not yet approved as authoritative Shared V5 (`DEC-07` pending). Distinguishes **raw CSV SHA-256** (`raw_source_sha256`) from **canonical semantic dataset fingerprint** (`canonical_dataset_fingerprint`).

---

## 1. Preimage Specification

`ml/dataset_fingerprint.py` computes `SHA-256(preimage)` over exact binary length-prefixed framing (`>I` big-endian uint32 lengths) and disjoint 1-byte semantic tags:

| Tag | Semantic Type | Binary Encoding | Notes |
|---|---|---|---|
| `b"S"` | UTF-8 String | `b"S" + >I(len) + utf8_bytes` | Exact codepoints; no whitespace/Unicode normalization |
| `b"I"` | Signed 64-bit Integer | `b"I" + >q(int_val)` | Strictly rejects `bool` |
| `b"B"` | Binary Indicator `{0, 1}` | `b"B" + (b"\x01" \| b"\x00")` | Strictly rejects `bool` and values outside `{0, 1}` |
| `b"F"` | Finite IEEE-754 float64 | `b"F" + >d(float_val)` | Normalizes `-0.0` to `+0.0`; rejects `NaN` and `Inf` |
| `b"N"` | Approved Structural Missing | `b"N"` | Permitted only in the 5 nullable historical float predictors |

### 1.1 Header Framing Order
1. Magic prefix `b"CKD_CANONICAL_DATASET_V1"`
2. `DATASET_FINGERPRINT_PROTOCOL_VERSION` (`"m1-dataset-fingerprint-v1"`, `b"S"`)
3. `dataset_version` (`"V2"`, `b"S"`)
4. `feature_schema_version` (`"2.0"`, `b"S"`)
5. `target_schema_identity` (`"simulated_decline_5pct_12m:binary_classification:12m"`, `b"S"`)
6. `feature_bundle` (`"full_v2"`, `b"S"`)
7. `partition_identity` (`"train"`, `b"S"`)
8. `ROW_ORDERING_POLICY` (`"canonical_landmark_id_asc"`, `b"S"`)
9. `row_count` (`b"I"`), `feature_count` (`b"I"`)
10. For each predictor in `ORDERED_V2_PREDICTORS`: `(col_name, semantic_type_tag)` (`b"S"`, `b"S"`)

### 1.2 Record Framing Order
Records are sorted canonically by unique `landmark_id` (ascending string/UTF-8 order). Each row encodes:
`landmark_id (S)` -> `patient_id (S)` -> `prediction_month (I)` -> `split (S)` -> `y (B)` -> 37 predictors in `ORDERED_V2_PREDICTORS` order.

---

## 2. Row Ordering & Identity Distinction

- **Raw Source Identity (`raw_source_sha256`)**: Exact byte hash of the input CSV file. Sensitive to row permutation or header column permutation.
- **Canonical Dataset Identity (`canonical_dataset_fingerprint`)**: Order-independent across CSV row/column permutations because rows sort canonically by `landmark_id` and columns project onto `ORDERED_V2_PREDICTORS`.
- **Ordered Context Alignment**: `DatasetContext` stores rows in that exact canonical `landmark_id`-sorted order so downstream Phase 5 grouped CV receives deterministic, reproducible row ordering without relying on input CSV file order.
- **Actual V2 Fingerprint Status**: `NOT_EXECUTED_OS_ISOLATION_UNAVAILABLE` (`M1-P4-001`). Never fabricated from historical metadata.
