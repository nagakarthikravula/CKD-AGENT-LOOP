"""Phase 4.1 regression tests for M1-P4-006: error sanitization across exceptions and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ml.config import PRIMARY_TARGET_COLUMN
from ml.data_errors import DataPipelineError
from ml.data_loader import load_synthetic_development_data
from scripts.verify_development_dataset import main as cli_main
from tests.phase4_fixtures import build_synthetic_rows, load_test_dev_config, rows_to_csv_bytes


def _assert_no_sentinel(exc: DataPipelineError, sentinel: str) -> None:
    payload = json.dumps(exc.to_dict())
    combined = f"{exc!s} {exc!r} {exc.args!r} {payload}"
    assert sentinel not in combined
    assert sentinel.lower() not in combined.lower()
    assert exc.__cause__ is None


@pytest.mark.parametrize(
    "field_name,sentinel_value",
    [
        ("sex", "SENTINEL_BAD_SEX\nINJECTION"),
        ("split", "SENTINEL_RESTRICTED_PARTITION_SECRET"),
        ("prediction_month", "SENTINEL_999_CREDENTIAL_KEY"),
        (PRIMARY_TARGET_COLUMN, "SENTINEL_TARGET_SECRET"),
        ("age_years", "SENTINEL_RAW_FLOAT_VALUE"),
        ("patient_id", "null"),  # triggers identifier missing/invalid error cleanly
    ],
)
def test_m1_p4_006_validation_errors_do_not_leak_raw_values_or_chaining(
    tmp_path: Path, field_name: str, sentinel_value: str
) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(1)
    mutated = [{**r} for r in rows]
    mutated[0][field_name] = sentinel_value
    raw = rows_to_csv_bytes(header, mutated)

    with pytest.raises(DataPipelineError) as exc:
        load_synthetic_development_data(raw, config=cfg)
    _assert_no_sentinel(exc.value, "SENTINEL_")


def test_m1_p4_006_unexpected_header_duplicate_and_cli_sanitization(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = load_test_dev_config(tmp_path)
    header, rows = build_synthetic_rows(1)

    # Unexpected untrusted column name + long untrusted value + credential pattern
    leak_col = "SECRET_PASSWORD_PATIENT_12345"
    h_bad = [*header, leak_col]
    r_bad = [{**r, leak_col: "Bearer ghp_SUPERSECRET12345"} for r in rows]
    with pytest.raises(DataPipelineError) as exc_hdr:
        load_synthetic_development_data(rows_to_csv_bytes(h_bad, r_bad), config=cfg)
    _assert_no_sentinel(exc_hdr.value, "SECRET_PASSWORD")
    _assert_no_sentinel(exc_hdr.value, "ghp_SUPERSECRET")

    # CLI with invalid YAML containing sentinel value emits sanitized JSON with zero traceback
    bad_proj = tmp_path / "cli_bad_proj"
    (bad_proj / "configs" / "ml").mkdir(parents=True)
    (bad_proj / "configs" / "ml" / "development.yaml").write_text(
        "operation_scope: SENTINEL_SECRET_SCOPE\n", encoding="utf-8"
    )
    rc = cli_main(["--mode", "synthetic", "--project-root", str(bad_proj), "--json"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "SENTINEL_SECRET_SCOPE" not in captured.out
    assert "SENTINEL_SECRET_SCOPE" not in captured.err
    assert "Traceback" not in captured.err
