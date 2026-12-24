# CKD Agent Loop — Independent Judge Installation & Configuration Guide

- **Document Title:** M3 Final Judge Installation and Configuration Guide
- **Member Identity:** Praveen Kumar — Member 3, Independent Judge Engineer (Virtusa Jatayu Season 6 / Virtusa Jatayuvu)
- **Purpose:** Document reproducible virtual-environment setup, pinned dependencies, directory layout, configuration files, environment variables, and safe offline execution procedures for Member 3's Judge workspaces, alongside future Gate B+ configuration prerequisites.
- **Current Applicability:** Covers offline static inspection and qualified synthetic verification (`IMPLEMENTED_WITH_RECORDED_QUALIFICATIONS` for `M3_Judge_Contract_Proposal_V2/` and `SYNTHETICALLY_VERIFIED` for `M3_A17_1_Independent_Judge_Foundation_Hardening/`). *Note: Per `M3-A23` authorization rules, no installation or test commands were executed during documentation preparation.*
- **Source Evidence References:**
  - `M3_A17_1_Independent_Judge_Foundation_Hardening/pyproject.toml`, `configs/synthetic_policy.json`, `docs/M3_A17_Technical_Documentation.md`
  - `M3_Judge_Contract_Proposal_V2/reports/step_2_5_8_regression_results.txt`
  - `M3_Step1_Acceptance_Finalization/M3_Step1_Remaining_Dependency_Register.json`
- **Known Limitations:**
  - `numpy`, `scipy`, and `scikit-learn` are intentionally absent from the offline Judge virtual environment (`QUAL-01`).
  - Windows host accounts without `SeCreateSymbolicLinkPrivilege` skip the live OS symlink creation test (`QUAL-02`), while `7` simulated `lstat`/`fstat` path-safety tests execute cleanly.
  - Future Shared V5 (`2.0.0`), `DEC-14` artifact storage roots, and `DEC-15` isolated MLflow tracking stores are `PROPOSED_NOT_IMPLEMENTED`.
- **Remaining Dependencies:** Gate B Shared V5 approval, pinned `scikit-learn`/`numpy`/`scipy` parity verification (`QUAL-01`), privilege-enabled CI security runner (`QUAL-02`), and separate production MLflow/SQLite store configuration (`DEC-15` / `SB-01` / `SB-02`).

---

## 1. Supported Runtime & Verified Dependency Inventory

- **Operating System Verified:** Windows 10/11 (`win32`, `AMD64`, MSVC v1938) — POSIX-compatible standard-library design planned for cross-host CI (`CF-10`).
- **Supported Python Version:** **`Python 3.11.9`** (`requires-python = ">=3.11"`).
- **Verified Environment Package Inventory (`importlib.metadata` read-only snapshot from Judge `ckd-judge` environment):**
  - Core contract validation: `pydantic==2.14.4`, `pydantic_core==2.50.5`, `annotated-types==0.8.0`, `typing-inspection==0.4.5`, `typing_extensions==4.16.0`
  - Test runner & parsing: `pytest==8.4.2`, `pluggy==1.7.0`, `iniconfig==2.3.1`, `packaging==26.4`, `colorama==0.4.6`, `Pygments==2.21.0`, `PyYAML==6.0.2`
  - Packaging baseline: `pip==24.0`, `setuptools==65.5.0`
- **Synthetic Foundation (`M3_A17_1`) Runtime Dependencies (`pyproject.toml`):** `dependencies = []` (pure Python `3.11.9` standard library; zero ML/tracking runtime imports).

---

## 2. Portable Virtual Environment Setup (`PROPOSED_NOT_IMPLEMENTED` for Fresh Hosts — Documentation Only)

The commands below show how to initialize an isolated Python `3.11.9` virtual environment on a clean workstation using portable relative paths (`<VENV_DIR>` and `<WORKSPACE>`). **Do not execute during `M3-A23` documentation preparation.**

```powershell
# 1. Verify Python 3.11.9 interpreter availability
py -3.11 --version

# 2. Create an isolated virtual environment outside protected git checkouts
py -3.11 -m venv <VENV_DIR>\ckd-judge

# 3. Verify package consistency without mutating an existing baseline environment
<VENV_DIR>\ckd-judge\Scripts\python.exe -m pip check
```

To stage dependencies for an identical offline Judge contract environment from a fresh Python `3.11.9` venv *(only when environment provisioning is authorized)*:

```powershell
# Proposed fresh-host pinned installation matching the verified Judge baseline
<VENV_DIR>\ckd-judge\Scripts\python.exe -m pip install pydantic==2.14.4 pytest==8.4.2 PyYAML==6.0.2
```

> **Isolation Rule (`CKD` Governance):** Never install or upgrade Agent (`optuna`, `mlflow`) or ML (`scikit-learn`, `xgboost`, `joblib`) packages directly into an immutable historical verification environment (`ckd-judge`); use a separate isolated environment (`ckd-agent-review` or dedicated Gate B clean CI runner) for reference-library cross-checks (`QUAL-01`).

---

## 3. Project Directory Layout (Portable View)

```text
<PROJECTS_ROOT>/
  M3_Judge_Contract_Proposal_V2/                 # Provisional contracts (v1.0.0, PROTECTED)
    contracts/                                   # 11 Python modules (StrictContract + 31 models)
    docs/                                        # 10 Markdown contract specifications
    reports/                                     # Preserved step_2_5_x regression logs
    tests/                                       # 13 test suites (302 test defs / 2,134 items)
  M3_A17_1_Independent_Judge_Foundation_Hardening/ # Hardened synthetic foundation (V2)
    configs/synthetic_policy.json                # Non-production threshold config
    judge_foundation/                            # 12 stdlib modules (metrics, privacy, ledger, integrity)
    scripts/                                     # Synthetic demo & verification scripts
    tests/{unit,security,recovery,integration}/  # 8 test suites (41 test defs / 126 items)
    pyproject.toml                               # Package metadata + pytest -p no:cacheprovider
```

---

## 4. Configuration Files & Environment Variables

### 4.1 `configs/synthetic_policy.json` (`SYNTHETICALLY_VERIFIED`)

Located in `M3_A17_1_Independent_Judge_Foundation_Hardening/configs/synthetic_policy.json`:

| Key | Verified Synthetic Value | Governance Requirement |
|---|---|---|
| `policy_id` | `"synthetic_demo_policy_v1"` | Must pass `IDENTIFIER_RE` (`^[a-z0-9][a-z0-9_-]*$`, max 64 chars) |
| `policy_version` | `"1.0.0-synthetic"` | `policy.py` strictly enforces equality with `SUPPORTED_POLICY_VERSION` |
| `synthetic_only` | `true` | Must be boolean `true` (rejects accidental production policy activation) |
| `notice` | `"TEST_ONLY_SYNTHETIC_POLICY_NOT_APPROVED_PRODUCTION_THRESHOLDS"` | Mandatory explicit non-production marker |
| `default_threshold` | `0.5` | Fixed threshold aligned with `InitialCampaign` `0.5` convention |
| `require_integrity_pass` / `require_consistency_pass` | `true` / `true` | Fails closed (`SYNTHETIC_FAIL`) if prerequisites fail |
| `rules` / `baseline_comparisons` | `syn_min_auroc >= 0.70`, `syn_min_ap >= 0.65`, `syn_max_brier <= 0.30`, optional `syn_min_specificity >= 0.50`, `syn_beat_dummy_auroc > 0.05` | Strict synthetic demonstration gates only — **NOT** official clinical thresholds |

### 4.2 Environment Variables

| Variable | Value | Purpose |
|---|---|---|
| `PYTHONDONTWRITEBYTECODE` | `"1"` | Prevents `__pycache__/*.pyc` mutations in protected read-only baselines. |
| `PYTHONPATH` | `"."` (workspace-scoped) | Resolves local `contracts` or `judge_foundation` imports cleanly when invoking `-B`. |

*Zero credentials, API tokens, database passwords, or restricted cloud paths are required or embedded.*

---

## 5. Previously Verified vs. Proposed Commands

### 5.1 Previously Verified Offline Commands (Captured in Historical Logs — Do NOT Re-run in `M3-A23`)

1. **Provisional Judge Contract Regression (`M3_Judge_Contract_Proposal_V2/`, preserved `step_2_5_8_regression_results.txt` -> `2,134 passed in 2.58s`):**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE = "1"
   Set-Location <PROJECTS_ROOT>\M3_Judge_Contract_Proposal_V2
   <VENV_DIR>\ckd-judge\Scripts\python.exe -B -m pytest tests -v -p no:cacheprovider
   ```
2. **Hardened Synthetic Foundation Suite (`M3_A17_1_Independent_Judge_Foundation_Hardening/`, preserved `wp7_consolidated_pytest.log` -> `125 passed, 1 skipped in 2.94s`):**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE = "1"
   Set-Location <PROJECTS_ROOT>\M3_A17_1_Independent_Judge_Foundation_Hardening
   <VENV_DIR>\ckd-judge\Scripts\python.exe -B -m pytest tests -p no:cacheprovider -v
   ```
3. **Hardened Synthetic End-to-End Demo (`M3_A17_1_Independent_Judge_Foundation_Hardening/`, preserved `wp7_synthetic_demo.log` -> `exit 0`, `"passed": true`):**
   ```powershell
   $env:PYTHONDONTWRITEBYTECODE = "1"
   Set-Location <PROJECTS_ROOT>\M3_A17_1_Independent_Judge_Foundation_Hardening
   <VENV_DIR>\ckd-judge\Scripts\python.exe -B scripts\run_synthetic_demo.py
   ```

### 5.2 Proposed Future Commands (`PROPOSED_NOT_IMPLEMENTED` — Blocked Until Gate B–E Authorization)

- **Shared V5 Cross-Verification (`CF-11`, `QUAL-01`):** Execution of `ITEST-01`..`ITEST-18` and differential `MetricsReport` checks against pinned `scikit-learn`/`numpy` in an authorized Gate B CI environment.
- **Privilege-Enabled Filesystem Symlink Suite (`CF-10`, `QUAL-02`):** Running `tests/security/test_artifact_integrity_and_path_safety.py` inside a symlink-capable runner (`SeCreateSymbolicLinkPrivilege` or POSIX CI) to achieve `0 skipped`.

---

## 6. Safe Local Execution Boundaries & Troubleshooting

- **Protected Baseline Rule:** Never run bare `pytest` without `-p no:cacheprovider` or `python -B` inside protected workspaces (`M3_Judge_Contract_Proposal_V2/`), as `.pytest_cache` or `__pycache__` writes invalidate baseline checksum verification (`48` non-cache files + `25` preserved caches).
- **Windows Unprivileged Symlink Skip (`QUAL-02`):** On standard Windows user accounts, `os.symlink()` raises `OSError` privilege errors; `test_symlink_escape_rejected_if_platform_permits_symlink` skips explicitly while all `7` simulated `lstat`/`fstat` failure checks still execute.
- **Bytecode / Path Isolation Conflicts:** If local import resolution pulls stale cached modules, clear `PYTHONPATH` and launch Python explicitly via `<VENV_DIR>\ckd-judge\Scripts\python.exe -B`.
- **SQLite Lock Contention (`SyntheticLedger`):** `ledger.py` configures `PRAGMA journal_mode = WAL` and `busy_timeout_ms`; tests verify concurrent thread safety only on disposable temporary files (`synthetic_runtime/`), never shared network shares.

---

## 7. Future Integration Configuration Requirements (`Gate B` – `Gate E`)

| Future Integration Area | Required Configuration / Control | Governance Status |
|---|---|---|
| Shared Contract Wire Schema | Pin `wire_schema_version = "2.0.0"` (`Shared V5`) and `Registry 1.6.0` successor bindings | `PENDING_COLLECTIVE_APPROVAL` |
| Artifact Storage Root (`DEC-14` / Gate A Item 3) | Separate read-only historical root (`production_lineage_eligible=False`) and canonical `<campaign_id>/<experiment_id>/attempt_<NNN>/pipeline.joblib` root | `PENDING_COLLECTIVE_APPROVAL` |
| MLflow Tracking Isolation (`DEC-15`) | Separate `ckd-agent-loop-official-eval` store & backend ACLs isolated from `ckd-agent-loop-v2-dev` (`308803300337269109`), plus physical `VALIDATION` vs `FINAL` split | `PENDING_COLLECTIVE_APPROVAL` |
| Durable Governance Ledgers (`SB-01` / `SB-02`) | Atomic SQLite WAL persistence for validation allowances, final single-use allowance, Stage-1 contradiction guard, and public projection stores | `PROPOSED_NOT_IMPLEMENTED` |
