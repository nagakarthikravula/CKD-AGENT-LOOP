"""Phase 11 public projection, correspondence, privacy, and non-approval tests (Section 34)."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

import pytest

from agent.errors import FinalProjectionError
from agent.final_approval.models import FinalEvaluatorScenario, MockPublicFinalEvaluationResult
from agent.final_approval.projection import project_public_result
from agent.final_approval.verification import verify_public_result_integrity
from agent.mocks.final_evaluator import MockFinalEvaluator
from tests.agent.phase11_helpers import make_frozen_campaign_env, sha256_hex


def test_public_projection_excludes_private_metrics_and_preserves_safety_flags(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-proj")
    svc = env["final_service"]
    env["operator"].issue_authorization(campaign_id="camp-p11-proj", handover=env["handover"])
    pub, app, dec, _ = svc.execute_reserved_evaluation(
        "camp-p11-proj", evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    )

    priv = svc.repository.get_private_result("camp-p11-proj")
    assert priv is not None and "synthetic_holdout_auroc" in priv.synthetic_diagnostic_metrics

    # Public outputs and exported JSON must never contain private diagnostic metrics or secrets
    pub_json = json.dumps(svc.export_permitted_terminal_evidence("camp-p11-proj"))
    for forbidden in ("synthetic_holdout_auroc", "synthetic_holdout_pr_auc", "synthetic_holdout_brier", "synthetic_diagnostic_metrics", "0.8712", "error_summary"):
        assert forbidden not in pub_json

    status_json = svc.inspect_status("camp-p11-proj").model_dump_json()
    assert "synthetic_diagnostic_metrics" not in status_json

    for obj in (pub, dec, app):
        assert obj is not None
        assert obj.synthetic is True
        assert obj.execution_mode == "mock"
        assert obj.production_approved is False
        assert obj.clinical_approved is False
        assert obj.final_evaluation_authorized is False
        assert obj.final_evaluation_performed is False
        assert obj.synthetic_final_authorized is True
        assert obj.synthetic_final_execution_completed is True


def test_public_projection_without_private_and_tampering_rejected(
    tmp_path: Path, valid_agent_config
) -> None:
    env = make_frozen_campaign_env(tmp_path, valid_agent_config, campaign_id="camp-p11-tpub")
    svc = env["final_service"]

    # Unauthorized public projection without persisted private evidence
    with pytest.raises(FinalProjectionError, match="without persisted private evidence"):
        svc.repository.persist_public_projection_atomically(campaign_id="camp-p11-tpub")

    env["operator"].issue_authorization(campaign_id="camp-p11-tpub", handover=env["handover"])
    pub, _, _, _ = svc.execute_reserved_evaluation(
        "camp-p11-tpub", evaluator=MockFinalEvaluator(scenario=FinalEvaluatorScenario.FAIL)
    )
    priv = svc.repository.get_private_result("camp-p11-tpub")
    assert priv is not None

    # Public tampering & private/public correspondence mismatch rejected
    bad_pub = pub.model_copy(update={"public_result_digest": sha256_hex("tampered-pub")})
    with pytest.raises(FinalProjectionError):
        verify_public_result_integrity(bad_pub, private_result=priv)

    # Different private record fails correspondence
    other_pub = project_public_result(priv)
    altered_pub = other_pub.model_copy(update={"artifact_sha256": sha256_hex("wrong-art")})
    with pytest.raises(FinalProjectionError):
        verify_public_result_integrity(altered_pub, private_result=priv)

    # Corrupted stored public DB record fails replay
    conn = sqlite3.connect(env["reg_db"])
    conn.execute(
        "UPDATE synthetic_final_public_results SET record_json = ? WHERE campaign_id = ?;",
        (bad_pub.model_dump_json(), "camp-p11-tpub"),
    )
    conn.commit()
    conn.close()
    with pytest.raises(FinalProjectionError):
        svc.execute_reserved_evaluation("camp-p11-tpub", evaluator=MockFinalEvaluator())
