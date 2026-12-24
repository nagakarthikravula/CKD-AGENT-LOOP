"""Focused Phase 13 (M1-A25) runner control, tripwire, and exit-status enforcement tests.

Does NOT rerun the full 424-test Phase 12 suite. Uses only disposable sentinel files and
isolated simulated state dicts — zero fits, zero real dataset access, zero genuine mutations.
"""

from __future__ import annotations

import builtins
import io
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.run_phase12_nonfitting_tests import (
    evaluate_final_disposition,
    install_nonfitting_guards,
    is_prohibited_dataset_path,
)


def _baseline_ok_state() -> dict[str, Any]:
    return {
        "pytest_exit_code": 0,
        "required_positive_controls_passed": True,
        "tripwires_active": True,
        "unexpected_prohibited_operations": 0,
        "ledger_preserved": True,
        "artifact_preservation_verified": True,
        "mlflow_preservation_verified": True,
        "shared_boundary_preserved": True,
        "telemetry_complete": True,
        "evidence_written": True,
    }


@pytest.mark.parametrize(
    ("label", "overrides", "expected_rc"),
    [
        ("1_ledger_preservation_fails", {"ledger_preserved": False}, 1),
        ("2_artifact_preservation_fails", {"artifact_preservation_verified": False}, 1),
        ("3_mlflow_preservation_fails", {"mlflow_preservation_verified": False}, 1),
        ("4_positive_control_fails", {"required_positive_controls_passed": False}, 1),
        ("5_unexpected_tripwire_interception", {"unexpected_prohibited_operations": 1}, 1),
        ("6_missing_telemetry", {"telemetry_complete": None, "ledger_preserved": "NOT_VERIFIED"}, 1),
        ("7_pytest_fails_preservation_ok", {"pytest_exit_code": 1}, 1),
        ("8_all_required_conditions_pass", {}, 0),
    ],
)
def test_preservation_exit_status_enforcement_8_cases(label: str, overrides: dict[str, Any], expected_rc: int) -> None:
    st = _baseline_ok_state()
    st.update(overrides)
    disp, rc, reasons = evaluate_final_disposition(st)
    assert rc == expected_rc, f"{label}: got rc={rc}, disp={disp}, reasons={reasons}"
    if expected_rc == 0:
        assert disp == "PASS_ALL_GATES_SATISFIED"
        assert reasons == []
    else:
        assert disp == "FAILED_CLOSED"
        assert len(reasons) >= 1


def test_dataset_path_normalization_case_and_traversal(tmp_path: Path) -> None:
    sentinel_root = tmp_path / "data" / "datasets"
    sentinel_root.mkdir(parents=True)
    # Mixed case + parent traversal representation
    variants = [
        sentinel_root / "train.csv",
        sentinel_root / ".." / "datasets" / "TRAIN.CSV",
        Path(str(sentinel_root).upper()) / "validation.csv",
        REPO_ROOT / "data" / "datasets" / "train.csv",
        REPO_ROOT / "scripts" / ".." / "data" / "datasets" / "train.csv",
    ]
    for v in variants:
        assert is_prohibited_dataset_path(v, extra_roots=(sentinel_root,)) is True
    # Safe non-dataset path remains allowed
    assert is_prohibited_dataset_path(tmp_path / "safe_notes.txt", extra_roots=(sentinel_root,)) is False


def test_multi_route_dataset_and_subprocess_guards(tmp_path: Path) -> None:
    sdir = tmp_path / "blocked_data"
    sdir.mkdir()
    scsv = sdir / "dummy.csv"
    scsv.write_text("x\n1\n", encoding="utf-8")

    with install_nonfitting_guards(extra_dataset_roots=(sdir,)) as tel:
        with pytest.raises(PermissionError):
            builtins.open(scsv, "r")
        with pytest.raises(PermissionError):
            io.open(scsv, "r")
        with pytest.raises(PermissionError):
            scsv.open("r")
        with pytest.raises(PermissionError):
            scsv.read_bytes()
        with pytest.raises(PermissionError):
            scsv.read_text(encoding="utf-8")
        with pytest.raises(PermissionError):
            os.open(str(scsv), os.O_RDONLY)
        with pytest.raises(PermissionError):
            pd.read_csv(scsv)
        with pytest.raises(PermissionError):
            subprocess.Popen(["python", "-c", "pass", str(scsv)])
    assert len(tel.dataset_blocks) == 7
    assert len(tel.subprocess_dataset_blocks) == 1
