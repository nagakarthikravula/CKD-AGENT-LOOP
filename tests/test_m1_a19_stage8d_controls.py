"""Focused M1-A19 Stage 8D access control & non-fitting denial tests (zero train.csv access)."""

from __future__ import annotations

import pytest

from ml.data_errors import DataErrorCode, DataPipelineError
from ml.stage8d_verification import (
    STAGE8D_AUTHORIZATION_REFERENCE,
    Stage8DAuthorizationHandle,
    create_stage8d_authorization_handle,
    load_stage8d_authorized_research_dataset,
)
from ml.training_accounting import predictive_fit_tripwire


def test_stage8d_loader_defaults_expired_tokens_overrides_and_closed_handle_denied() -> None:
    """Prove Stage 8D loader fails closed on every unauthorized/expired/override/closed path without reading train.csv."""
    handle = create_stage8d_authorization_handle(authorization_reference=STAGE8D_AUTHORIZATION_REFERENCE)

    # 1. Default disabled
    with pytest.raises(DataPipelineError) as e_def:
        load_stage8d_authorized_research_dataset()
    assert e_def.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # 2. Missing handle / wrong handle / expired M1-A10/11/18 references rejected
    for bad_ref in (
        None,
        "",
        "M1-A10-FINAL-AUTH-01",
        "M1-A11-AUTH-01",
        "M1-A18-PHASE8C-BOUNDED-SYNTHETIC-15FIT-01",
        "SIMULATION_ONLY_TEST",
    ):
        with pytest.raises(DataPipelineError) as e_ref:
            load_stage8d_authorized_research_dataset(
                research_mode_enabled=True,
                stage8d_data_authorized=True,
                authorization_reference=bad_ref,
                authorization_handle=handle,
            )
        assert e_ref.value.code == DataErrorCode.DATA_ACCESS_DENIED

    # 3. Caller-supplied path/hash/scope/fingerprint overrides prohibited at interface level
    for extra in (
        {"dataset_relative_path": "data/datasets/validation.csv"},
        {"dataset_scope": "OFFICIAL_VALIDATION"},
        {"expected_raw_sha256": "0" * 64},
        {"expected_size_bytes": 123},
        {"expected_canonical_fingerprint": "a" * 64},
        {"verify_source_schemas": False},
    ):
        with pytest.raises(TypeError):
            load_stage8d_authorized_research_dataset(  # type: ignore[call-arg]
                research_mode_enabled=True,
                stage8d_data_authorized=True,
                authorization_reference=STAGE8D_AUTHORIZATION_REFERENCE,
                authorization_handle=handle,
                **extra,
            )

    # 4. Closed handle fails closed before touching disk
    handle.close(reason="TEST_CLOSURE")
    assert handle.state == "CLOSED"
    with predictive_fit_tripwire() as trip:
        with pytest.raises(DataPipelineError) as e_closed:
            load_stage8d_authorized_research_dataset(
                research_mode_enabled=True,
                stage8d_data_authorized=True,
                authorization_reference=STAGE8D_AUTHORIZATION_REFERENCE,
                authorization_handle=handle,
            )
        assert e_closed.value.code == DataErrorCode.DATA_ACCESS_DENIED
        assert trip.actual_underlying_predictive_fits == 0
