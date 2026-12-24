# M3-A17.1 — Isolated Independent Judge Foundation (`judge_foundation` V2 Hardened)

> **Classification:** `SYNTHETIC_JUDGE_FOUNDATION_ONLY` — Corrected & hardened isolated foundation (`M3-A17-1-FOUNDATION-HARDENING-01`) using Python 3.11.9 standard library and synthetic resources only. **NOT** an approved production Judge runtime, Shared V5 (`2.0.0`), `SB-01`/`SB-02`, or Gate B closure.

## Key Hardening Additions (`M3-A17.1` / V2)
- **`judge_foundation/privacy.py` (`A17-F01`):** Replaced generic container recursion with `14`-field explicit `SYNTHETIC_FIELD_SCHEMA_SPEC` validators, non-bool integer bounds, exact enumeration allowlists, valid mathematical `brier_skill_score <= 1.0` domain support, strict nested sub-object schemas (`summary_metrics`, `verification_metadata`), and static controlled `sanitize_exception_message`.
- **`judge_foundation/artifact_integrity.py` (`A17-F02` & `A17-F03`):** Enforced conservative ASCII canonical relative paths (rejecting Windows ADS/colons, schemes, extended namespaces, percent-encoding, traversal, and reserved device names with extensions), fail-closed `os.lstat()` handling (raising structured errors rather than returning `False`), file-descriptor pre/post `lstat`/`fstat` bounded snapshot verification, and strict `\A[a-f0-9]{64}\Z` `fullmatch()` SHA-256 syntax validation.
- **Documentation & Evidence:** `docs/M3_A17_Technical_Documentation.md` (updated 24-section specification), `docs/M3_A17_1_Canonical_Path_Validation_Specification.md`, `verification/M3_A17_1_Privacy_Field_Schema_Inventory.csv`, `verification/M3_A17_1_Final_Source_Inventory.csv`.

## Safe Execution
```powershell
$env:PYTHONDONTWRITEBYTECODE = "1"
<VENV_DIR>\ckd-judge\Scripts\python.exe -B scripts\run_synthetic_demo.py
<VENV_DIR>\ckd-judge\Scripts\python.exe -B -m pytest tests -p no:cacheprovider -v
```
