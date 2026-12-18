# Numeric Conversion Policy (`M1-P4-007`)

## Strict Lexical & Representational Bounds (`ml/data_loader.py`, `ml/dataset_fingerprint.py`)

| Type | Grammar / Bound | Behavior on Violation |
|---|---|---|
| Integer (`visit_count`, binary indicators, `prediction_month`, target) | `re.ASCII` regex `^[+-]?[0-9]+$`, len <= 64, `[-2^63, 2^63 - 1]` | Controlled `DataPipelineError` (`DATA_TYPE_INVALID` / `DATA_TARGET_INVALID`); never `OverflowError` or >4300-digit `ValueError`. |
| Unicode digits (`"٢"`), underscores (`"1_000"`), hex (`"0x10"`), booleans (`"true"`), floats in int columns (`"2.0"`) | Rejected before `int()` | Controlled `DataPipelineError(DATA_TYPE_INVALID)` / `DATA_TARGET_INVALID`. |
| Float predictors | `re.ASCII` regex decimal/scientific, len <= 64, `math.isfinite(float(raw))` | Overflow (`1e500`, `inf`, `-inf`) -> `DATA_NONFINITE_VALUE`; NaN tokens -> `DATA_TYPE_INVALID` (empty string `""` only for nullable missingness). |
| Underflow & binary64 precision | IEEE-754 binary64 (`float64` / `>d`) | Valid decimal tokens below binary64 subnormal range (e.g. `1e-400`) underflow deterministically to `+0.0`/`-0.0`; `-0.0` normalizes to `+0.0` in `m1-dataset-fingerprint-v1`. |
| Canonical encoder `encode_canonical_int` | Signed `int64` check before `struct.pack(">q", ...)` | Controlled `DataPipelineError(DATA_TYPE_INVALID)` instead of `struct.error`. |
