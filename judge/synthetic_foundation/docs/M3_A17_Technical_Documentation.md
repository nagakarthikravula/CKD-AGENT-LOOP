# M3-A17 / M3-A17.1 — Isolated Judge Foundation Technical Documentation

**Assignments:** `M3-A17` (`V1`) & `M3-A17.1` Hardening Revision (`M3-A17-1-FOUNDATION-HARDENING-01`, `V2`)  
**Scope:** Isolated synthetic Python `3.11.9` stdlib foundation (`judge_foundation`) — **NOT** production Judge or Shared V5  

---

## 1. Project Overview and Assignment Scope
`M3-A17` implemented isolated internal foundation primitives for independent binary metric evaluation, metric-summary verification, bounded artifact digest inspection, path containment, disposable SQLite operation ledgers with crash recovery, deterministic synthetic policy rules, and allowlist-based privacy sanitization. `M3-A17.1` resolves findings `A17-F01`–`A17-F05` and qualifications `A17-Q05`–`A17-Q08` strictly inside this isolated synthetic package.

## 2. Independent Foundation Architecture
The `judge_foundation` package comprises `12` pure-Python modules with unidirectional imports rooted at `errors.py`, zero runtime external imports (`shared`, `ml`, `agent`, `contracts`, `mlflow`, `joblib`, `pickle`, `sklearn`), and internal synthetic types only.

## 3. Workspace Organization
Isolated non-Git correction workspace: `judge_foundation/`, `tests/{unit,security,recovery,integration}/`, `configs/synthetic_policy.json`, `scripts/`, `docs/`, `reports/`, `matrices/`, `raw_logs/`, `verification/`, `v1_preserved_evidence/`, `synthetic_runtime/` (disposable), `deliverables/`, `README.md`, and `pyproject.toml`.

## 4. Installation and Environment Requirements
- Verified on Python `3.11.9`, Windows-10 `AMD64`, `pytest==8.4.2`, zero runtime third-party packages (`numpy`/`scikit-learn`/`scipy` not installed in `ckd-judge` venv).

## 5. Safe Execution Instructions
```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
<VENV_DIR>\ckd-judge\Scripts\python.exe -B scripts\run_synthetic_demo.py
<VENV_DIR>\ckd-judge\Scripts\python.exe -B -m pytest tests -p no:cacheprovider -v
```

## 6. Numeric Input Validation
`judge_foundation/numeric_validation.py` enforces strict 1D binary integer `{0, 1}` labels (rejecting `bool`, `float`, `str`, nested lists, empty inputs) and finite `[0.0, 1.0]` probabilities without clipping, remapping, or raw array leakage in errors.

## 7. Metric Definitions and Mathematical Conventions
`judge_foundation/metrics.py` implements `12` provisional binary metrics (`threshold = 0.5`, positive iff `p >= threshold`, confusion matrix `((TN, FP), (FN, TP))`): Wilcoxon tie-aware `AUROC`, tie-grouped step-function `Average Precision` (not trapezoidal), `accuracy`, `precision`, `recall`, `specificity`, `f1_score`, `balanced_accuracy`, `brier_score`, `positive_prevalence`, `observation_count`, plus non-fitting `ECE`/`MCE`/`BSS` diagnostics (`compute_calibration_diagnostics`).

## 8. Undefined Metric Handling
Undefined metrics are explicitly `None` with diagnostic keys in `undefined_reasons`: single-class `auroc`, all-zero `average_precision`, zero-denominator `precision`/`recall`/`specificity`, and dependent `f1_score`/`balanced_accuracy`.

## 9. Metric Consistency Verification
`judge_foundation/metric_consistency.py` (`verify_metric_consistency`, `1e-6` tolerance) checks required/unexpected fields, non-finite values, domain bounds, exact counts, `[[TN, FP], [FN, TP]]` orientation (including TP-first and transpose swap regressions added under `A17-Q05`), thresholds, and `None`/defined consistency.

## 10. Internal Error Taxonomy
`judge_foundation/errors.py` defines `11` internal `JF_*` codes and `INACTIVE_ADAPTER_MAPPING_INVENTORY` pointing cleanly to future Shared/Judge error mappings without activating them.

## 11. Artifact Integrity, Strict Digest Syntax & Bounded FD Reads (`A17-F02` / `A17-F03`)
`judge_foundation/artifact_integrity.py` requires independently supplied `TrustedArtifactMetadata(relative_path, expected_sha256, expected_size_bytes, trusted_source_tag)`.
- **`A17-F03` Strict SHA-256 Syntax:** `validate_sha256_hex` enforces `\A[a-f0-9]{64}\Z` with `fullmatch()` and `.isascii()`, eliminating Python regex `$` trailing-newline matching and rejecting uppercase, whitespace, non-hex, and non-ASCII values.
- **File Identity & Bounded Snapshot (`read_bounded_file_snapshot`):** Opens file descriptor (`os.O_RDONLY | O_BINARY` and `O_NOFOLLOW` where available), verifies regular file mode (`stat.S_ISREG`), matches `(st_dev, st_ino)` across `pre_lstat` vs `os.fstat` pre-read and `post_lstat`/`post_fd_stat` post-read on `max_size_bytes + 1` bounded buffers, and verifies digest/size on the single buffer. Explicitly returns `origin_authenticated=False`, `deserialization_authorized=False`, and notes that external post-verification TOCTOU races outside OS locking remain possible.

## 12. Canonical Path Safety, Fail-Closed Inspection & Platform Limitations (`A17-F02`)
`validate_safe_relative_path` enforces conservative canonical ASCII POSIX paths (detailed in `M3_A17_1_Canonical_Path_Validation_Specification.md`), rejecting Windows Alternate Data Streams (`sample.txt:stream`), colons, URI schemes (`file:`, `https:`), drive-relative/UNC/extended namespace paths, traversal (`..`, `.`), empty segments (`//`), backslashes, percent-encoding (`%20`), non-ASCII ambiguity, trailing dots/spaces, and reserved Windows device stems (`CON.txt`, `NUL.json`, `COM1.bin`, `LPT1.txt`).
- **Fail-Closed `is_link_or_reparse_point()`:** `os.lstat()` errors never return `False`; `FileNotFoundError` raises `FoundationIntegrityError`, `PermissionError` and `OSError` raise `FoundationPathError`, and non-reg/non-dir modes raise `FoundationPathError`.
- **Platform Limitation (`QUAL-02` / `A17-Q06`):** Real Windows symlink testing remains `SKIPPED` cleanly under unprivileged host accounts while all `7` simulated `lstat`/`fstat` failure & swap scenarios pass.

## 13. SQLite Ledger Schema
`judge_foundation/ledger.py` manages disposable `sqlite3` databases (`schema_version="1.0.0-synthetic"`, `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL`, `BEGIN IMMEDIATE`) with `ledger_meta`, `synthetic_operations` (`UNIQUE(idempotency_key)`), and `synthetic_audit_events`.

## 14. Transaction and Concurrency Design
`reserve_operation` enforces atomic `max_capacity`, deterministic `DUPLICATE_REPLAY`, and fail-closed `JF_LEDGER_CONFLICT` on mismatched replay digests. Local SQLite threat model: API guarantees do not prevent direct OS-admin mutation of the `.db` file outside the application.

## 15. Recovery and Reconciliation
`judge_foundation/ledger_recovery.py` blocks automatic retry of in-flight `RUNNING` / `INTERRUPTED` operations on restart by transitioning them to `RECONCILIATION_REQUIRED`.

## 16. Synthetic Policy Configuration
`judge_foundation/policy.py` requires `synthetic_only=True` and `policy_version="1.0.0-synthetic"`, rejecting contradictory bounds and enforcing `SYNTHETIC_FAIL > SYNTHETIC_INCONCLUSIVE > SYNTHETIC_PASS > SYNTHETIC_NOT_APPLICABLE`.

## 17. Privacy & Field-Specific Disclosure Controls (`A17-F01`)
`judge_foundation/privacy.py` enforces `SYNTHETIC_FIELD_SCHEMA_SPEC` across all `14` allowlisted keys: strict non-bool integer domain (`0..10_000_000`) on `observation_count`, explicit enums on `notice` / `overall_outcome` / `ledger_state` / `error_code`, bounded identifiers (`IDENTIFIER_RE`), validated collection schema (`rule_dispositions` max `32`), strict nested sub-object schemas (`summary_metrics` with unit `[0,1]` metrics & mathematically valid `brier_skill_score <= 1.0`; `verification_metadata` with `policy_evaluated`, `rule_count`, `baseline_checked`), defense-in-depth regex guards, and controlled static `sanitize_exception_message`.

## 18. Synthetic Fixture Design
`judge_foundation/synthetic_fixtures.py` preserves `14` deterministic fixture sets with zero genuine datasets or fitted models.

## 19. Demonstration Walkthrough
`scripts/run_synthetic_demo.py` validates end-to-end compatibility with hardened privacy/integrity layers (`SYNTHETIC_JUDGE_FOUNDATION_DEMONSTRATION_ONLY`, exit `0`).

## 20. Comprehensive Testing, Preserved History & Verification (`A17-Q05` / `A17-Q07` / `A17-Q08`)
- Original V1 `83` unique test items (`82` passed, `1` skipped) and `cp02_fix1.diff` are reconciled and preserved (`2.54s` pytest session vs `4.047s` wall-clock timing). Corrected V2 suite expands adversarial coverage across privacy schemas (`A17-F01`), paths/ADS/schemes/lstat (`A17-F02`), strict digests (`A17-F03`), and asymmetric orientation swaps (`A17-Q05`).
- Prohibited-operation accounting explicitly maps all `30` restrictions (`P01`–`P30`), and comprehensive traceability maps every individual requirement cleanly.

## 21. Troubleshooting
Set `PYTHONDONTWRITEBYTECODE=1` and run with `python -B -m pytest tests -p no:cacheprovider`. Real Windows symlink creation tests skip safely when privilege is absent.

## 22. Security Assumptions and Limitations
Simulated `os.lstat` / `os.fstat` verification establishes code failure paths, not elevated NTFS security or kernel-level TOCTOU prevention. SHA-256 checks prove bit-identity against `TrustedArtifactMetadata`, not producer origin or deserialization safety.

## 23. Future Shared V5 Adaptation Requirements
Production integration requires replacing internal schemas with Shared V5 (`2.0.0`), `DEC-14 Option B` transfer/origin authentication, `DEC-15` tracking store isolation, `SB-01` contradiction guards, and `SB-02` atomic persistence.

## 24. Deferred Official Judge Runtime Milestones
`Gate B`, `Shared V5`, `DEC-14`, `DEC-15`, `M1-A28`, `M2-A31.1`, Judge Steps `2.6`–`2.14`, official validation, and restricted final evaluation remain unactivated and unauthorized.
