# Development Access Threat Model

## 1. Threat Tiers Distinguished

| Tier | Description | Enforced Control | Complete Security Boundary? |
|---|---|---|---|
| 1 | Accidental API misuse (missing context, unvalidated data) | Typed constructors & `DatasetContext` invariant verification | Software integrity guard only |
| 2 | Malformed/adversarial CSV input (bad encoding, overflow, leakage cols) | Strict UTF-8/CSV parser, ASCII numeric grammar, schema allowlist | Input validation boundary |
| 3 | Caller-controlled paths & config overrides | `ml.config.path_policy`, relative path allowlist, sha mismatch rejection | Application defense-in-depth |
| 4 | Forged Python context / static token objects | Removal of `_validated_construction_token`, full invariant verification, `FailClosedPhase41AuthorityVerifier` | Fail-closed in-process discipline |
| 5 | Mutable pandas/dict handles corrupting validated state | Private `_X`/`_y`/`_groups`/`_metadata`/`_validation_report` + defensive `deep=True` copies + fingerprint recomputation | In-process mutation guard |
| 6 | Filesystem aliasing (symlinks, junctions) & read-time replacement | `O_NOFOLLOW`, `is_symlink()`, `fstat`/`lstat` inode/size/mtime/SHA-256 verification | Partial (residual same-user hard-link/TOCTOU risks documented) |
| 7 | Arbitrary Python code under same unrestricted OS user | **OUT OF SCOPE of Python checks**: same OS identity (`bimmer\nagak`) can directly call OS APIs to open `validation.csv` | **NO** — requires OS isolation (Phase 4.2) |
| 8 | Independently enforced runtime restrictions | Restricted container mount or dedicated least-privilege OS account + ACLs (`Phase42AuthorityVerifier`) | True OS boundary (Deferred to Phase 4.2) |

## 2. Residual Limitations

Frozen dataclasses, private attributes, Python types, Pydantic validators, virtual environments, environment variables, and filename conventions **never** constitute an operating-system security boundary when protected files share the same unrestricted host user.
