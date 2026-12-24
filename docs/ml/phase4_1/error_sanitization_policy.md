# Error Sanitization Policy (`M1-P4-006`)

## Public Diagnostics Boundary

- `ml/data_errors.py` restricts `DataPipelineError.safe_context` to an explicit allowlist of safe keys (`_ALLOWED_SAFE_CONTEXT_KEYS`).
- Column labels pass through `safe_schema_column_label()` which outputs the identifier ONLY if present in `_ALLOWLISTED_V2_COLUMNS`; untrusted column names become `"<UNTRUSTED_COLUMN>"`.
- Control characters (`\x00-\x1f`, `\x7f`) are stripped and messages are truncated cleanly.
- Raw exceptions (`UnicodeDecodeError`, `csv.Error`, `ValueError`, `OSError`, `ConfigurationError`) are converted using `raise DataPipelineError(...) from None` so `__cause__` never carries raw patient records, credentials, or filesystem paths.
- `scripts/verify_development_dataset.py` wraps both `--mode synthetic` and `--mode real` execution in controlled JSON/console failure handlers, preventing raw Python tracebacks or sentinel echoes to stdout/stderr.
