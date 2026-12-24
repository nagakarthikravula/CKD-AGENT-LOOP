"""End-to-end synthetic foundation integration and platform reparse guard tests (Phase 8-9)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from judge_foundation.artifact_integrity import FILE_ATTRIBUTE_REPARSE_POINT, is_link_or_reparse_point
from judge_foundation.errors import FoundationPathError
from judge_foundation.synthetic_runner import DEMONSTRATION_NOTICE, run_end_to_end_synthetic_demo


def test_end_to_end_synthetic_demo_runner(tmp_path: Path) -> None:
    policy_path = Path(__file__).resolve().parents[2] / "configs" / "synthetic_policy.json"
    report = run_end_to_end_synthetic_demo(tmp_path / "syn_rt", policy_path)
    assert report.passed is True
    assert report.notice == DEMONSTRATION_NOTICE
    assert report.scenario_pass_summary["overall_outcome"] == "SYNTHETIC_PASS"
    assert report.duplicate_replay_status == "DUPLICATE_REPLAY"
    assert report.failure_scenario_outcome == "SYNTHETIC_FAIL"
    assert report.reconciliation_scenario_decision == "TRANSITIONED_INTERRUPTED_TO_RECONCILIATION"
    assert report.remaining_capacity == 1


def test_synthetic_demo_cli_exit_zero_and_notice() -> None:
    root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [sys.executable, "-B", str(root / "scripts" / "run_synthetic_demo.py")],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0
    assert DEMONSTRATION_NOTICE in proc.stdout


def test_reparse_point_detection_simulated_lstat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    f = tmp_path / "dummy.txt"
    f.write_bytes(b"x")

    def fake_lstat(_path: object) -> SimpleNamespace:
        return SimpleNamespace(st_mode=0o100644, st_file_attributes=FILE_ATTRIBUTE_REPARSE_POINT)

    monkeypatch.setattr(os, "lstat", fake_lstat)
    assert is_link_or_reparse_point(f) is True
