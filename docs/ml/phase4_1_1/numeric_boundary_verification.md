# Numerical Boundary Verification (`M1-P4-010`)

## Root Cause Reproduced on V2

In V2 `ml/data_context.py::verify_integrity()`, numeric predictor validation used unguarded `fv = float(v)` after `isinstance(v, (int, float, np.integer, np.floating))`, allowing `10**10000` or `10**400` in an `object`-dtype pandas column to raise an uncontrolled `OverflowError`. Similarly, `ml/dataset_fingerprint.py::build_fingerprint_preimage_bytes` called `int(meta_months[idx])` and `int(y_vals[idx])` before strict type guards.

## Corrected V3 Implementation

- Added authoritative shared helpers in `ml/dataset_fingerprint.py`:
  - `validate_strict_int64_scalar(value, *, col_name, min_value=..., max_value=..., is_target=False)`
  - `validate_strict_float64_scalar(value, *, col_name, allow_missing)`
- Applied both shared helpers uniformly in:
  1. `ml/dataset_fingerprint.py` (`encode_canonical_int`, `encode_canonical_binary`, `encode_canonical_float`, and preimage loop)
  2. `ml/data_context.py::DatasetContext.verify_integrity()`
  3. `ml/data_validator.py::validate_parsed_dataset()`
- Preserved binary64 underflow and `-0.0 -> +0.0` canonicalization without altering interpreter limits or NumPy global error settings.
