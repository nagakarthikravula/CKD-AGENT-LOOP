# Common Contract Safeguards (Provisional Proposal V2)

> **Provisional Status Notice:** All schemas and types in `contracts/common.py` belong to the isolated **Judge Contract Proposal V2** and are **provisional proposal types only**. They are **not** authoritative V4 shared schemas and do not claim V4 compatibility or full D01–D11 compliance until the authoritative V4 source is inspected and downstream components are implemented.

---

## 1. Implemented Safeguards (Step 2.5.1 Baseline + Hardening)

### 1.1 Strict Base Contract Configuration (`StrictContract`)
- `strict=True` prevents implicit coercion from strings/booleans into integers, floats, or identifiers.
- `extra="forbid"` rejects unexpected or unknown fields at model boundaries.
- `frozen=True` blocks attribute reassignment after construction.
- `validate_default=True` enforces constraint checks on default values when an instance relies on a default.
- `revalidate_instances="always"` forces revalidation when pre-existing model instances are nested into another `StrictContract`.
- `allow_inf_nan=False` rejects `NaN`, `+inf`, and `-inf` across model fields.

### 1.2 Portable Identifier Syntax & Windows Reserved Device-Name Rejection (`PortableId`)
- Enforces strict `str` input, length `1..64`, and lowercase ASCII pattern `^[a-z0-9][a-z0-9_-]*$` (rejecting empty strings, leading `-`/`_`, uppercase letters, whitespace, newlines, and path separators `/` or `\`).
- Appends `AfterValidator(_reject_windows_reserved_id)` using case-insensitive `value.casefold()` lookup to reject all 22 Windows reserved DOS/device names:
  - `con`, `prn`, `aux`, `nul`
  - `com1` through `com9`
  - `lpt1` through `lpt9`
- Valid prefixed/suffixed identifiers such as `con-1`, `aux_model`, `com10`, and `lpt10` remain permitted.
- **Boundary of guarantee:** This syntax and reserved-name check does **not** by itself establish complete Windows filesystem security (e.g., path-length limits, runtime collisions, or OS-level directory traversal if unsafe path joins are used).

### 1.3 Attempt Range Separation (M1-V3-002)
- `InitialCampaignAttempt` strictly enforces `[1, 2]` (`strict=True, ge=1, le=2`) for initial campaign attempts and must not be relaxed.
- `AttemptNumber` enforces `[1, 10000]` (`strict=True, ge=1, le=10000`) for general attempt numbering contexts.
- Canonical identity uses `(campaign_id, experiment_id)` for logical experiments and `(campaign_id, experiment_id, attempt)` for executions without introducing an independent `trial_id`.

### 1.4 Digest Syntax & Numerical Primitive Bounds
- `Sha256Hex` enforces exact 64-character lowercase hexadecimal syntax (`^[a-f0-9]{64}$`).
- `Probability` enforces finite `float` values in `[0.0, 1.0]`.
- `NonNegativeInt` enforces strict `int >= 0` (rejecting `bool`, `str`, `float`).
- `NonNegativeFloat` enforces finite `float >= 0.0`.
- `SCHEMA_VERSION` is pinned to `"1.0.0"` (`SchemaVersion = Literal["1.0.0"]`).
- `METRIC_ABSOLUTE_TOLERANCE` is pinned to `1e-6` (absolute tolerance only, D11).

---

## 2. Mandatory Operational & Design Rules for Proposal Consumers

### 2.1 Mandatory Validation at Untrusted Boundaries
- All untrusted inputs (CLI payloads, JSON/YAML artifacts, IPC/agent messages, persisted manifests) **must** enter via `Model.model_validate(...)` or `Model(**data)`.
- Unvalidated `model_construct(...)` and `model_copy(update=...)` **must not** be used with untrusted or unverified inputs because they bypass all Pydantic field and validator checks.
- Any `model_copy(update=...)` on trusted objects that alters validated fields must be explicitly revalidated via `Model.model_validate(...)` before crossing a trust boundary.

### 2.2 Nested Immutability Requirements
- Pydantic `frozen=True` provides **shallow immutability only**: mutable containers (`list`, `dict`, `set`) stored on a frozen model can still be mutated in place without triggering validation.
- Downstream proposal contracts should prefer immutable container types (`tuple`, nested `StrictContract` instances). Mutable containers must not be introduced into downstream contracts without an explicit defensive-copy and revalidation strategy.

### 2.3 Safe Validation Error Handling (D10 — Structured Error Privacy)
- Pydantic `ValidationError` instances by default may embed `input_value` inside `error["input"]` and exception string representations.
- Error handlers and structured Judge diagnostics **must not** expose raw rejected input values (which may contain sensitive paths, tokens, or restricted data). Log/emit only sanitized field paths (`loc`), error `type`, and fixed policy messages (or format with `include_input=False`).

### 2.4 Retained Numeric Semantics & Domain Limits
- Pydantic `strict=True` on `float` fields (`Probability`, `NonNegativeFloat`) continues to accept `int` inputs (e.g., `0`, `1`) and `-0.0`. Downstream contracts must not assume `int` or `-0.0` are rejected at this layer.
- `NonNegativeInt` and `NonNegativeFloat` impose no upper bounds; downstream domain schemas must specify explicit `le` bounds where required (D07) and enforce Brier score bounds/semantics (D08).
- Mathematical consistency checks using `METRIC_ABSOLUTE_TOLERANCE` (`1e-6`) must use **absolute** tolerance (`abs(a - b) <= METRIC_ABSOLUTE_TOLERANCE`), never relative tolerance.

---

## 3. Pending / Future Requirements (Not Yet Implemented in Step 2.5.1)

1. **Runtime Case-Insensitive Uniqueness Enforcement (D06):** Preventing collisions between identifiers that differ only in case or normalization across runtime registries and Windows NTFS directories.
2. **Mixed-Case V4 Identifier Compatibility:** Inspecting the authoritative V4 shared-contract source and defining an explicit compatibility/mapping layer without silently altering V4 semantics.
3. **Actual Artifact & Split-Manifest Integrity Verification (M1-V3-004):** `Sha256Hex` checks format only; cryptographic SHA-256 verification against actual file bytes and canonical split manifests remains to be implemented in subsequent stages.
4. **Canonical Serialization Decisions:** Standardizing deterministic JSON key ordering, `-0.0` normalization (if needed prior to hashing), float precision, and cross-platform line-ending rules for canonical digest computation.
5. **Downstream Domain Schemas & Structured Error Models (D07–D11):** Implementing candidate identity, artifact reference, metric evaluation, and privacy-preserving error contracts in later authorized steps.
