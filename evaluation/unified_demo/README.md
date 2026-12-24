# Portable Unified Evaluation Dashboard

Publication-safe Member 1 dashboard source (`127.0.0.1` localhost-only, Python stdlib only, zero CDN dependencies).

- Launch: `python -B launcher.py` (or `START_DEMO.bat` / `START_DEMO.ps1`).
- Missing external packages (Member 2 Agent & Member 3 Judge) gracefully display `COMPONENT_PACKAGE_REQUIRED` — **no restricted third-party payloads are embedded or redistributed**.
- To bind separately obtained authorized packages locally (never committed to Git): copy `config/components.example.json` to `config/components.local.json` and fill in `result_json` / `working_dir`, or set `CKD_AGENT_RESULT_JSON` / `CKD_JUDGE_DEMO_DIR`.
