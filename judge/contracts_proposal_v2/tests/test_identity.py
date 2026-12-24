"""Synthetic regression tests for provisional candidate identity contracts."""

import pytest
from pydantic import ValidationError

from contracts.common import StrictContract
from contracts.identity import (
    CandidateExecutionIdentity,
    InitialCampaignExecutionIdentity,
    LogicalExperimentIdentity,
)


class IdentityBoundaryWrapper(StrictContract):
    identity: CandidateExecutionIdentity


class InitialIdentityBoundaryWrapper(StrictContract):
    identity: InitialCampaignExecutionIdentity


def valid_logical_payload():
    return {
        "campaign_id": "campaign-001",
        "experiment_id": "experiment-001",
    }


def valid_execution_payload():
    return {
        "campaign_id": "campaign-001",
        "run_id": "run-001",
        "experiment_id": "experiment-001",
        "attempt": 1,
    }


# ---------------------------------------------------------------------------
# A. Logical identity tests
# ---------------------------------------------------------------------------


def test_valid_logical_identity_and_deterministic_key():
    first = LogicalExperimentIdentity(**valid_logical_payload())
    second = LogicalExperimentIdentity(**valid_logical_payload())

    assert first.campaign_id == "campaign-001"
    assert first.experiment_id == "experiment-001"
    assert first.logical_key() == ("campaign-001", "experiment-001")
    assert first.logical_key() == second.logical_key()


@pytest.mark.parametrize("missing_field", ["campaign_id", "experiment_id"])
def test_logical_identity_missing_required_fields(missing_field):
    payload = valid_logical_payload()
    del payload[missing_field]

    with pytest.raises(ValidationError):
        LogicalExperimentIdentity(**payload)


@pytest.mark.parametrize("extra_field", ["unexpected", "trial_id", "run_id"])
def test_logical_identity_rejects_unexpected_fields_and_trial_id(extra_field):
    payload = valid_logical_payload()
    payload[extra_field] = "extra-001"

    with pytest.raises(ValidationError):
        LogicalExperimentIdentity(**payload)


@pytest.mark.parametrize("field", ["campaign_id", "experiment_id"])
@pytest.mark.parametrize(
    "bad_value",
    [
        123,
        True,
        None,
        ["campaign-001"],
        "",
        "con",
        "prn",
        "aux",
        "nul",
        "com1",
        "lpt9",
        "CAMPAIGN-001",
        "Exp-001",
        "../escape",
        "nested/path",
        "nested\\path",
    ],
)
def test_logical_identity_rejects_invalid_identifiers(field, bad_value):
    payload = valid_logical_payload()
    payload[field] = bad_value

    with pytest.raises(ValidationError):
        LogicalExperimentIdentity(**payload)


def test_logical_identity_is_frozen():
    identity = LogicalExperimentIdentity(**valid_logical_payload())

    with pytest.raises(ValidationError):
        identity.experiment_id = "experiment-002"


# ---------------------------------------------------------------------------
# B. Execution identity tests
# ---------------------------------------------------------------------------


def test_valid_execution_identity_and_deterministic_keys():
    first = CandidateExecutionIdentity(**valid_execution_payload())
    second = CandidateExecutionIdentity(**valid_execution_payload())

    assert first.logical_key() == ("campaign-001", "experiment-001")
    assert first.execution_key() == ("campaign-001", "experiment-001", 1)
    assert first.execution_key() == second.execution_key()


@pytest.mark.parametrize("attempt", [1, 10000])
def test_execution_identity_general_attempt_boundaries_accepted(attempt):
    payload = valid_execution_payload()
    payload["attempt"] = attempt

    model = CandidateExecutionIdentity(**payload)
    assert model.attempt == attempt
    assert model.execution_key() == ("campaign-001", "experiment-001", attempt)


@pytest.mark.parametrize("bad_attempt", [0, 10001, True, False, "1", 1.0, 1.5])
def test_execution_identity_invalid_attempts_rejected(bad_attempt):
    payload = valid_execution_payload()
    payload["attempt"] = bad_attempt

    with pytest.raises(ValidationError):
        CandidateExecutionIdentity(**payload)


@pytest.mark.parametrize("extra_field", ["trial_id", "unexpected_field"])
def test_execution_identity_rejects_trial_id_and_extra_fields(extra_field):
    payload = valid_execution_payload()
    payload[extra_field] = "value-001"

    with pytest.raises(ValidationError):
        CandidateExecutionIdentity(**payload)


@pytest.mark.parametrize("attempt", [1, 2])
def test_initial_campaign_execution_identity_allows_only_attempts_1_and_2(attempt):
    payload = valid_execution_payload()
    payload["attempt"] = attempt

    model = InitialCampaignExecutionIdentity(**payload)
    assert isinstance(model, CandidateExecutionIdentity)
    assert model.attempt == attempt
    assert model.execution_key() == ("campaign-001", "experiment-001", attempt)


@pytest.mark.parametrize("bad_attempt", [0, 3, 10000])
def test_initial_campaign_execution_identity_rejects_out_of_range_attempts(bad_attempt):
    payload = valid_execution_payload()
    payload["attempt"] = bad_attempt

    with pytest.raises(ValidationError):
        InitialCampaignExecutionIdentity(**payload)


def test_different_run_ids_preserve_canonical_execution_and_logical_keys():
    run_a = CandidateExecutionIdentity(**valid_execution_payload())
    payload_b = valid_execution_payload()
    payload_b["run_id"] = "run-002"
    run_b = CandidateExecutionIdentity(**payload_b)

    assert run_a.run_id != run_b.run_id
    assert run_a.logical_key() == run_b.logical_key()
    assert run_a.execution_key() == run_b.execution_key()


def test_different_attempts_produce_different_execution_keys_same_logical_key():
    attempt_1 = CandidateExecutionIdentity(**valid_execution_payload())
    payload_2 = valid_execution_payload()
    payload_2["attempt"] = 2
    attempt_2 = CandidateExecutionIdentity(**payload_2)

    assert attempt_1.logical_key() == attempt_2.logical_key()
    assert attempt_1.execution_key() != attempt_2.execution_key()


def test_different_experiments_and_campaigns_produce_different_keys():
    base = CandidateExecutionIdentity(**valid_execution_payload())

    diff_exp_payload = valid_execution_payload()
    diff_exp_payload["experiment_id"] = "experiment-002"
    diff_exp = CandidateExecutionIdentity(**diff_exp_payload)

    diff_camp_payload = valid_execution_payload()
    diff_camp_payload["campaign_id"] = "campaign-002"
    diff_camp = CandidateExecutionIdentity(**diff_camp_payload)

    assert base.logical_key() != diff_exp.logical_key()
    assert base.execution_key() != diff_exp.execution_key()
    assert base.logical_key() != diff_camp.logical_key()
    assert base.execution_key() != diff_camp.execution_key()


def test_corrupted_identity_rejected_at_validation_boundaries():
    corrupted_exec = CandidateExecutionIdentity.model_construct(
        campaign_id="con",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=0,
    )
    with pytest.raises(ValidationError):
        IdentityBoundaryWrapper(identity=corrupted_exec)

    corrupted_initial = InitialCampaignExecutionIdentity.model_construct(
        campaign_id="campaign-001",
        run_id="run-001",
        experiment_id="experiment-001",
        attempt=3,
    )
    with pytest.raises(ValidationError):
        InitialIdentityBoundaryWrapper(identity=corrupted_initial)


# ---------------------------------------------------------------------------
# E. Serialization round-trip tests
# ---------------------------------------------------------------------------


def test_identity_json_serialization_round_trip():
    logical = LogicalExperimentIdentity(**valid_logical_payload())
    execution = CandidateExecutionIdentity(**valid_execution_payload())
    initial = InitialCampaignExecutionIdentity(**valid_execution_payload())

    logical_rt = LogicalExperimentIdentity.model_validate_json(logical.model_dump_json())
    execution_rt = CandidateExecutionIdentity.model_validate_json(execution.model_dump_json())
    initial_rt = InitialCampaignExecutionIdentity.model_validate_json(initial.model_dump_json())

    assert logical_rt == logical
    assert logical_rt.logical_key() == logical.logical_key()
    assert execution_rt == execution
    assert execution_rt.execution_key() == execution.execution_key()
    assert initial_rt == initial
    assert initial_rt.execution_key() == initial.execution_key()
