# Independent Judge Component (`judge/`)

- **Responsible Member:** Praveen Kumar — Member 3, Independent Judge Engineer (Virtusa Jatayu Season 6)
- **Non-Clinical Disclaimer:** **The CKD Agent Loop and its Judge components are NOT clinically validated.** Zero genuine patient data, holdout datasets, or production clinical models have been evaluated.

## 1. Purpose & Responsibility
Member 3 isolates candidate evaluation authority from Member 1 (ML training) and Member 2 (Autonomous optimization agent) to prevent evaluation leakage, enforce immutable artifact integrity and provenance bindings, fence duplicate or crashed runs, and redact private metrics from public feedback.

## 2. Repository Layout Under `judge/`
- `judge/contracts_proposal_v2/` (`v1.0.0` provisional Pydantic contracts): `11` contract modules, `13` test suites (`2,134` historical passing tests), sanitized specs, `requirements.txt`, and `requirements-lock.txt`. **Provisional only — NOT approved Shared V5 (`2.0.0`).**
- `judge/synthetic_foundation/` (`M3-A17.1` V2 pure-stdlib package): `12` implementation modules (`judge_foundation/`), `8` test suites (`125` passed, `1` unprivileged OS-symlink skipped in historical V2 run), `configs/synthetic_policy.json`, sanitized docs, and `pyproject.toml`. **Strictly synthetic scope (`synthetic_only=true`).**
- `docs/judge/`: Architecture (with `10` Mermaid diagrams), documented AST code inventory, installation guide, historical verification summary, integration readiness plan, remediation CSV, demo guide, presentation notes, and 26 Q&As.

## 3. Separate Component Setup (`Python 3.11.9`)
```powershell
# A. Provisional Contract Proposal (requires Pydantic + Pytest)
Set-Location judge/contracts_proposal_v2
py -3.11 -m venv .venv_contracts
.\.venv_contracts\Scripts\python.exe -m pip install -r requirements.txt
$env:PYTHONDONTWRITEBYTECODE = "1"
.\.venv_contracts\Scripts\python.exe -B -m pytest tests -p no:cacheprovider -v

# B. Hardened Synthetic Foundation (Python >= 3.11 stdlib runtime; pytest for running tests)
Set-Location judge/synthetic_foundation
$env:PYTHONDONTWRITEBYTECODE = "1"
python -B -m pytest tests -p no:cacheprovider -v
```

## 4. Current Governance & Integration Limitations
- **Gate A:** `CLOSED` (specification alignment only) | **Gate B:** `OPEN`
- **`DEC-14` & `DEC-15`:** `OPEN` | **Shared V5 (`2.0.0`):** `NOT_COLLECTIVELY_APPROVED`
- **Controlled R2 release:** `WITHHELD` | **`M1-A28`:** `INACTIVE` | **Additional predictive attempts:** `0`
- Cross-member runtime integration, `DEC-14` binary artifact transfer, `DEC-15` isolated evaluation tracking, `QUAL-01` `sklearn` parity, official validation, and restricted final evaluation remain unexecuted pending collective Gate B–E approvals.
