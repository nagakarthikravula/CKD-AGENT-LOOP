"""Portable CKD Agent Loop Unified Dashboard Launcher (publication-safe, stdlib-only).

- Binds strictly to 127.0.0.1 (localhost only).
- Loads config/components.local.json if present; otherwise falls back cleanly to
  config/components.example.json and displays COMPONENT_PACKAGE_REQUIRED for
  external Agent/Judge packages not included in this GitHub repository.
- Fixed allowlisted actions only (shell=False; NO arbitrary commands from browser).
- Serves ONLY dashboard/ static assets. Sanitizes any internal path strings in HTTP outputs.
- Zero predictive fits, zero .joblib deserializations, zero dataset access.
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

DEMO_ROOT = Path(__file__).resolve().parent
DASHBOARD_DIR = DEMO_ROOT / "dashboard"
LOCAL_CONFIG = DEMO_ROOT / "config" / "components.local.json"
EXAMPLE_CONFIG = DEMO_ROOT / "config" / "components.example.json"

_PATH_PATTERNS = [
    re.compile(r"(?i)[A-Z]:\\Users\\[^\\/:*?\"<>|\s]+(?:\\[^\s'\",;)\]}]+)*"),
    re.compile(r"(?i)[A-Z]:/Users/[^/\s]+(?:/[^\s'\",;)\]}]+)*"),
    re.compile(r"(?i)/home/[^/\s]+(?:/[^\s'\",;)\]}]+)*"),
    re.compile(r"(?i)\\\\[^\s'\",;)\]}]+"),
]

# Embedded verified historical ML development metrics (Phase 9/10, 21,000 rows, 7,000 patients).
EMBEDDED_ML_METRICS = [
    {"model_type": "dummy_prior", "display_label": "Dummy Prior", "role": "Baseline (excluded)", "auroc": 0.499798, "auprc": 0.252536, "precision": None, "recall": 0.0, "f1": 0.0, "specificity": 1.0, "balanced_accuracy": 0.5, "accuracy": 0.747381, "brier": 0.188803, "ece": 0.0, "tn": 15695, "fp": 0, "fn": 5305, "tp": 0},
    {"model_type": "egfr_only_logistic_regression", "display_label": "eGFR-only LR", "role": "Baseline (excluded)", "auroc": 0.752082, "auprc": 0.476647, "precision": 0.428133, "recall": 0.683318, "f1": 0.526430, "specificity": 0.691494, "balanced_accuracy": 0.687406, "accuracy": 0.689429, "brier": 0.203688, "ece": 0.200378, "tn": 10853, "fp": 4842, "fn": 1680, "tp": 3625},
    {"model_type": "logistic_regression", "display_label": "Logistic Reg.", "role": "Primary", "auroc": 0.791253, "auprc": 0.550312, "precision": 0.464538, "recall": 0.693874, "f1": 0.556505, "specificity": 0.729659, "balanced_accuracy": 0.711766, "accuracy": 0.720619, "brier": 0.186541, "ece": 0.183786, "tn": 11452, "fp": 4243, "fn": 1624, "tp": 3681},
    {"model_type": "random_forest", "display_label": "Random Forest", "role": "Primary", "auroc": 0.799827, "auprc": 0.558011, "precision": 0.411528, "recall": 0.808860, "f1": 0.545512, "specificity": 0.609047, "balanced_accuracy": 0.708954, "accuracy": 0.659524, "brier": 0.188126, "ece": 0.189133, "tn": 9559, "fp": 6136, "fn": 1014, "tp": 4291},
    {"model_type": "xgboost", "display_label": "XGBoost", "role": "Primary", "auroc": 0.821626, "auprc": 0.582802, "precision": 0.527964, "recall": 0.638831, "f1": 0.578130, "specificity": 0.806945, "balanced_accuracy": 0.722888, "accuracy": 0.764476, "brier": 0.155572, "ece": 0.105577, "tn": 12665, "fp": 3030, "fn": 1916, "tp": 3389},
]

_STATE_LOCK = threading.Lock()
_STATE: dict[str, Any] = {}


def sanitize_text(val: str) -> str:
    out = val
    for pat in _PATH_PATTERNS:
        out = pat.sub("<LOCAL_PATH_REDACTED>", out)
    return out


def sanitize_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return sanitize_text(obj)
    if isinstance(obj, list):
        return [sanitize_obj(v) for v in obj]
    if isinstance(obj, dict):
        return {str(k): sanitize_obj(v) for k, v in obj.items()}
    return obj


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_config() -> dict[str, Any]:
    path = LOCAL_CONFIG if LOCAL_CONFIG.exists() else EXAMPLE_CONFIG
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_optional(raw: str) -> Path | None:
    if not raw or not str(raw).strip():
        return None
    p = Path(raw)
    return p if p.is_absolute() else (DEMO_ROOT / p).resolve()


def run_ml_demo() -> dict[str, Any]:
    cfg = _load_config()["components"]["ml"]
    script = _resolve_optional(cfg.get("script", ""))
    interp_raw = os.environ.get("CKD_ML_PYTHON") or cfg.get("interpreter", "")
    py = Path(interp_raw) if interp_raw else Path(sys.executable)
    t0 = time.monotonic()
    if not (script and script.exists() and py.exists()):
        res = {
            "status": "COMPONENT_PACKAGE_REQUIRED",
            "execution_mode": cfg["execution_mode"],
            "exit_code": None,
            "elapsed_seconds": 0.0,
            "executed_at_utc": _utc_now(),
            "stdout": "ML demo script not configured or unavailable.",
            "stderr": "",
        }
    else:
        try:
            proc = subprocess.run(
                [str(py), "-B", str(script)],
                capture_output=True,
                text=True,
                timeout=int(cfg.get("timeout_seconds", 25)),
                shell=False,
            )
            el = round(time.monotonic() - t0, 4)
            res = {
                "status": "LIVE_EXECUTION_PASSED" if proc.returncode == 0 else "LIVE_EXECUTION_FAILED",
                "execution_mode": cfg["execution_mode"],
                "exit_code": proc.returncode,
                "elapsed_seconds": el,
                "executed_at_utc": _utc_now(),
                "stdout": sanitize_text(proc.stdout[-12000:]),
                "stderr": sanitize_text(proc.stderr[-3000:]),
            }
        except subprocess.TimeoutExpired:
            res = {
                "status": "LIVE_EXECUTION_FAILED",
                "execution_mode": cfg["execution_mode"],
                "exit_code": -1,
                "elapsed_seconds": round(time.monotonic() - t0, 4),
                "executed_at_utc": _utc_now(),
                "stdout": "",
                "stderr": "ML demo timed out.",
            }
    with _STATE_LOCK:
        _STATE["components"]["ml"]["last_run"] = res
        _STATE["components"]["ml"]["status"] = res["status"]
    return res


def load_agent_evidence() -> dict[str, Any]:
    cfg = _load_config()["components"]["agent"]
    rp = _resolve_optional(os.environ.get("CKD_AGENT_RESULT_JSON") or cfg.get("result_json", ""))
    if not (rp and rp.exists()):
        res = {
            "status": "COMPONENT_PACKAGE_REQUIRED",
            "execution_mode": "AUTHORIZATION_REQUIRED",
            "result_classification": cfg["result_classification"],
            "loaded_at_utc": _utc_now(),
            "evidence": {},
            "note": "External authorized Agent evidence package is intentionally excluded from GitHub. Configure result_json in config/components.local.json or set CKD_AGENT_RESULT_JSON locally.",
        }
    else:
        raw = json.loads(rp.read_text(encoding="utf-8"))
        clean_ev = {k: sanitize_obj(v) for k, v in raw.items() if k != "workspace"}
        res = {
            "status": "RECORDED_SYNTHETIC_EXECUTION_EVIDENCE",
            "execution_mode": "RECORDED_SYNTHETIC_EXECUTION_EVIDENCE",
            "result_classification": raw.get("classification", cfg["result_classification"]),
            "loaded_at_utc": _utc_now(),
            "evidence": clean_ev,
        }
    with _STATE_LOCK:
        _STATE["components"]["agent"]["last_run"] = res
        _STATE["components"]["agent"]["status"] = res["status"]
    return res


def run_judge_demo() -> dict[str, Any]:
    cfg = _load_config()["components"]["judge"]
    wdir = _resolve_optional(os.environ.get("CKD_JUDGE_DEMO_DIR") or cfg.get("working_dir", ""))
    runner_name = cfg.get("runner_script", "run_judge_demo.py")
    if not (wdir and (wdir / runner_name).exists()):
        res = {
            "status": "COMPONENT_PACKAGE_REQUIRED",
            "execution_mode": "AUTHORIZATION_REQUIRED",
            "runner_reported_status": "NOT_CONFIGURED",
            "exit_code": None,
            "elapsed_seconds": 0.0,
            "executed_at_utc": _utc_now(),
            "output": None,
            "stderr": "External authorized Judge evidence package is intentionally excluded from GitHub. Configure working_dir in config/components.local.json or set CKD_JUDGE_DEMO_DIR locally.",
        }
    else:
        t0 = time.monotonic()
        try:
            proc = subprocess.run(
                [sys.executable, "-B", runner_name, "--json"],
                cwd=str(wdir),
                capture_output=True,
                text=True,
                timeout=int(cfg.get("timeout_seconds", 25)),
                shell=False,
            )
            el = round(time.monotonic() - t0, 4)
            parsed = json.loads(proc.stdout) if (proc.returncode == 0 and proc.stdout.strip()) else None
            passed = proc.returncode == 0 and isinstance(parsed, dict) and parsed.get("status") == "PASS"
            res = {
                "status": "LIVE_EXECUTION_PASSED" if passed else "LIVE_EXECUTION_FAILED",
                "execution_mode": "READ_ONLY_EVIDENCE_DEMONSTRATION",
                "runner_reported_status": parsed.get("status") if isinstance(parsed, dict) else "INVALID",
                "exit_code": proc.returncode,
                "elapsed_seconds": el,
                "executed_at_utc": _utc_now(),
                "output": sanitize_obj(parsed),
                "stderr": sanitize_text(proc.stderr[-3000:]),
            }
        except Exception as exc:
            res = {
                "status": "LIVE_EXECUTION_FAILED",
                "execution_mode": "READ_ONLY_EVIDENCE_DEMONSTRATION",
                "runner_reported_status": "ERROR",
                "exit_code": -1,
                "elapsed_seconds": round(time.monotonic() - t0, 4),
                "executed_at_utc": _utc_now(),
                "output": None,
                "stderr": sanitize_text(type(exc).__name__),
            }
    with _STATE_LOCK:
        _STATE["components"]["judge"]["last_run"] = res
        _STATE["components"]["judge"]["status"] = res["status"]
    return res


def initialize_state() -> None:
    cfg = _load_config()
    with _STATE_LOCK:
        _STATE.clear()
        _STATE.update({
            "project_title": cfg["project_title"],
            "designation": cfg["designation"],
            "config_source": "components.local.json" if LOCAL_CONFIG.exists() else "components.example.json",
            "governance": cfg["governance"],
            "components": {
                "ml": {
                    "label": cfg["components"]["ml"]["label"],
                    "status": "VERIFIED_RECORDED_EVIDENCE",
                    "execution_mode": cfg["components"]["ml"]["execution_mode"],
                    "repo_branch": cfg["components"]["ml"]["repo_branch"],
                    "published_commit": cfg["components"]["ml"]["published_commit"],
                    "metrics": EMBEDDED_ML_METRICS,
                    "last_run": None,
                },
                "agent": {
                    "label": cfg["components"]["agent"]["label"],
                    "status": "COMPONENT_PACKAGE_REQUIRED",
                    "execution_mode": "AUTHORIZATION_REQUIRED",
                    "last_run": None,
                },
                "judge": {
                    "label": cfg["components"]["judge"]["label"],
                    "status": "COMPONENT_PACKAGE_REQUIRED",
                    "execution_mode": "AUTHORIZATION_REQUIRED",
                    "last_run": None,
                },
            },
            "server_started_at_utc": _utc_now(),
        })
    run_ml_demo()
    load_agent_evidence()
    run_judge_demo()


class DemoHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, code: int, payload: Any) -> None:
        raw = json.dumps(sanitize_obj(payload), indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _send_static(self, rel_path: str) -> None:
        if rel_path not in {"index.html", "styles.css", "app.js"}:
            self._send_json(404, {"error": "Not found"})
            return
        fp = (DASHBOARD_DIR / rel_path).resolve()
        fp.relative_to(DASHBOARD_DIR.resolve())
        data = fp.read_bytes()
        ctype = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send_static("index.html")
        elif path in ("/styles.css", "/app.js"):
            self._send_static(path.lstrip("/"))
        elif path == "/api/state":
            with _STATE_LOCK:
                snap = json.loads(json.dumps(_STATE))
            self._send_json(200, snap)
        elif path == "/api/health":
            self._send_json(200, {"status": "OK", "service": "ckd-unified-demo-portable"})
        else:
            self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/run/ml":
            self._send_json(200, run_ml_demo())
        elif path == "/api/run/agent":
            self._send_json(200, load_agent_evidence())
        elif path == "/api/run/judge":
            self._send_json(200, run_judge_demo())
        elif path == "/api/run/all":
            self._send_json(200, {"ml": run_ml_demo(), "agent": load_agent_evidence(), "judge": run_judge_demo()})
        else:
            self._send_json(404, {"error": "Unsupported action"})


def _bind_server(host: str, base_port: int) -> tuple[ThreadingHTTPServer, int]:
    for port in range(base_port, base_port + 12):
        try:
            return ThreadingHTTPServer((host, port), DemoHandler), port
        except OSError:
            continue
    raise RuntimeError(f"Could not bind localhost port in range {base_port}..{base_port + 11}")


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    no_browser = "--no-browser" in args
    cfg = _load_config()
    initialize_state()
    srv, port = _bind_server(cfg.get("default_host", "127.0.0.1"), int(cfg.get("default_port", 8765)))
    url = f"http://{cfg.get('default_host', '127.0.0.1')}:{port}/"
    print(f"CKD Agent Loop Unified Dashboard (portable): {url}")
    if not no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
