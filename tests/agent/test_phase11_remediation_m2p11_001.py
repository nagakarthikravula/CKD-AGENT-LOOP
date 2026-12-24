"""Phase 11 V2 M2-P11-001 tests: trusted synthetic holdout identity, aliases, split changes & historical compatibility."""

from __future__ import annotations

import hashlib
from pathlib import Path
import sqlite3
import threading

import pytest

from agent.errors import FinalAuthorizationError, FinalHoldoutRegistryError, FinalReservationError
from agent.final_approval.models import (
    AllowanceStatus,
    FinalApprovalOutcome,
    FinalEvaluatorScenario,
    SYNTHETIC_HOLDOUT_ID_DEFAULT,
    SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT,
)
from agent.final_approval.service import FinalApprovalService
from agent.mock_contracts import SYNTHETIC_DATASET_SHA256, MockScenario, SyntheticRuntimeFacts
from agent.mocks.final_evaluator import MockFinalEvaluator
from agent.mocks.final_operator import MockIndependentOperator
from agent.mocks.selection_judge import MockSelectionJudge
from agent.mocks.trainer import MockTrainer
from agent.orchestration.controller import AutonomousCampaignController
from agent.registry import CampaignRegistry
from agent.registry_models import REGISTRY_SCHEMA_VERSION
from agent.selection.service import SelectionService
from agent.storage.sqlite_registry import SqliteCampaignRegistry
from tests.agent.phase11_helpers import make_frozen_campaign_env, sha256_hex


def _make_frozen_in_shared_db(
    root: Path,
    cfg,
    cid: str,
    *,
    shared_db: Path,
    split_manifest_id: str | None = None,
):
    root.mkdir(parents=True, exist_ok=True)
    reg = CampaignRegistry(SqliteCampaignRegistry(shared_db))
    facts = SyntheticRuntimeFacts(trusted_n_jobs=cfg.resource_policy.runtime_n_jobs)
    if split_manifest_id is not None:
        facts = facts.model_copy(update={"split_manifest_id": split_manifest_id})
    trainer = MockTrainer(
        trusted_n_jobs=cfg.resource_policy.runtime_n_jobs,
        scenario=MockScenario.PASS,
    )
    ctrl = AutonomousCampaignController(
        config=cfg,
        campaign_registry=reg,
        trainer=trainer,
        judge=None,
        provenance_provider=trainer,
        runtime_facts=facts,
        optuna_storage_path=root / f"{cid}_study.sqlite3",
        campaign_id=cid,
        run_id=f"run-{cid}",
    )
    try:
        ctrl.initialize_campaign()
        ctrl.run_campaign(max_steps=4)
        ctrl.request_permanent_stop(reason=f"Close {cid}")
        ho = ctrl.build_development_handover()
        sel = SelectionService(
            config=cfg,
            campaign_registry=reg,
            trial_registry=ctrl.trial_registry,
            study_manager=ctrl.study_manager,
        )
        snap = sel.build_selection_snapshot(ho)
        sel.create_evaluation_plan(ho)
        judge = MockSelectionJudge()
        for idx, cand in enumerate(snap.optimized_candidates):
            sel.ingest_synthetic_feedback(
                ho,
                judge.evaluate_candidate(
                    snapshot=snap,
                    candidate=cand,
                    scenario="eligible_pass" if idx == 0 else "fail",
                    eval_suffix=f"{cid[-6:]}-{idx}",
                ),
            )
        sel.close_synthetic_evidence_set(ho)
        sel.select_champion(ho)
        freeze, _ = sel.freeze_champion(ho)
    finally:
        ctrl.close()

    return (
        reg,
        ho,
        freeze,
        FinalApprovalService(config=cfg, campaign_registry=reg),
        MockIndependentOperator(config=cfg, campaign_registry=reg),
    )


def test_p11_001_registered_identity_unregistered_and_original_alias_bypass_rejected(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #1, #2, #3, #5, #6, #7, #8, #9, #11, #12, #16."""

    env1 = make_frozen_campaign_env(tmp_path / "c1", valid_agent_config, campaign_id="cmp-m2p11-001-a")
    shared_db = env1["reg_db"]
    svc1: FinalApprovalService = env1["final_service"]
    op1: MockIndependentOperator = env1["operator"]

    # #16 Agent cannot register protected holdout identities or reset allowances
    assert not hasattr(svc1, "register_synthetic_holdout")
    assert not hasattr(svc1, "register_holdout_alias")
    assert not hasattr(svc1, "reset_allowance")

    # #2 Unregistered arbitrary holdout rejected fail-closed
    with pytest.raises(FinalHoldoutRegistryError, match="Unregistered"):
        op1.issue_authorization(
            campaign_id="cmp-m2p11-001-a",
            handover=env1["handover"],
            synthetic_holdout_id="arbitrary-unregistered-holdout",
        )

    # #11 Case variation of default canonical holdout rejected fail-closed
    with pytest.raises((FinalHoldoutRegistryError, FinalAuthorizationError)):
        op1.issue_authorization(
            campaign_id="cmp-m2p11-001-a",
            handover=env1["handover"],
            synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT.upper(),
        )

    # #1 Valid built-in registered canonical holdout succeeds once
    auth1, created1 = op1.issue_authorization(
        campaign_id="cmp-m2p11-001-a",
        handover=env1["handover"],
        synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
    )
    assert created1 is True
    assert auth1.canonical_holdout_id == SYNTHETIC_HOLDOUT_ID_DEFAULT
    assert auth1.synthetic_dataset_lineage == SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT
    ev1 = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    pub1, app1, _, _ = svc1.execute_reserved_evaluation("cmp-m2p11-001-a", evaluator=ev1)
    assert pub1.terminal_outcome == FinalApprovalOutcome.MOCK_FINAL_APPROVED
    assert app1 is not None and ev1.invocation_count == 1

    # #12 Restart after consumption sees persistent CONSUMED allowance & approved ref
    reg_restart = CampaignRegistry(SqliteCampaignRegistry(shared_db))
    svc_restart = FinalApprovalService(config=valid_agent_config, campaign_registry=reg_restart)
    allow_rec = svc_restart.repository.get_allowance(SYNTHETIC_HOLDOUT_ID_DEFAULT)
    assert allow_rec is not None and allow_rec.allowance_status == AllowanceStatus.CONSUMED
    assert svc_restart.get_approved_reference("cmp-m2p11-001-a") == app1

    # Second campaign with a NEW freeze (#9), NEW authorization attempt (#6), NEW protocol (#7), NEW policy (#8)
    _, ho2, _, svc2, op2 = _make_frozen_in_shared_db(
        tmp_path / "c2", valid_agent_config, "cmp-m2p11-001-b", shared_db=shared_db
    )

    # #3 Original V1 alias bypass string ("unregistered-holdout-alias-v2") now rejected!
    with pytest.raises(FinalHoldoutRegistryError, match="Unregistered"):
        op2.issue_authorization(
            campaign_id="cmp-m2p11-001-b",
            handover=ho2,
            synthetic_holdout_id="unregistered-holdout-alias-v2",
        )

    # Attempting to register a second canonical ID claiming the SAME synthetic dataset lineage rejected
    with pytest.raises(FinalHoldoutRegistryError, match="already belongs"):
        op2.register_synthetic_holdout(
            canonical_holdout_id="alias-hijack-same-lineage",
            synthetic_dataset_lineage=SYNTHETIC_HOLDOUT_LINEAGE_DEFAULT,
        )

    # #5-#9 Same canonical holdout blocked across campaign/protocol/policy/freeze/auth
    with pytest.raises(FinalAuthorizationError, match="already CONSUMED"):
        op2.issue_authorization(
            campaign_id="cmp-m2p11-001-b",
            handover=ho2,
            synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
            synthetic_final_protocol_version="mock-v2-changed-proto",
            synthetic_final_policy_version="phase11-changed-policy",
        )

    assert svc2.get_approved_reference("cmp-m2p11-001-b") is None
    assert ev1.invocation_count == 1


def test_p11_001_registered_aliases_and_changed_development_split_share_allowance(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #4 (registered alias shares canonical allowance) & #10 (changed split_manifest_id cannot reset)."""

    env1 = make_frozen_campaign_env(tmp_path / "s1", valid_agent_config, campaign_id="cmp-m2p11-split-1")
    shared_db = env1["reg_db"]
    op1: MockIndependentOperator = env1["operator"]

    op1.register_holdout_alias(
        canonical_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
        alias_label="mock-holdout-ckd-v2-alias-alpha",
    )
    # Authorize via alias on campaign 1 and execute
    auth1, _ = op1.issue_authorization(
        campaign_id="cmp-m2p11-split-1",
        handover=env1["handover"],
        synthetic_holdout_id="mock-holdout-ckd-v2-alias-alpha",
    )
    assert auth1.canonical_holdout_id == SYNTHETIC_HOLDOUT_ID_DEFAULT
    ev = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    env1["final_service"].execute_reserved_evaluation("cmp-m2p11-split-1", evaluator=ev)

    # Campaign 2 uses DIFFERENT split_manifest_id on same dataset_fingerprint
    other_split = sha256_hex("different-dev-split-manifest-v9")
    _, ho2, frz2, _, op2 = _make_frozen_in_shared_db(
        tmp_path / "s2",
        valid_agent_config,
        "cmp-m2p11-split-2",
        shared_db=shared_db,
        split_manifest_id=other_split,
    )
    assert frz2.split_manifest_id == other_split

    # Neither canonical ID nor registered alias can bypass consumed allowance after split change
    with pytest.raises(FinalAuthorizationError, match="already CONSUMED"):
        op2.issue_authorization(
            campaign_id="cmp-m2p11-split-2",
            handover=ho2,
            synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
        )
    with pytest.raises(FinalAuthorizationError, match="already CONSUMED"):
        op2.issue_authorization(
            campaign_id="cmp-m2p11-split-2",
            handover=ho2,
            synthetic_holdout_id="mock-holdout-ckd-v2-alias-alpha",
        )
    assert ev.invocation_count == 1


def test_p11_001_concurrent_reservation_equivalent_identities_allows_only_one(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #13: concurrent reservation using canonical ID vs registered alias admits at most one."""

    env1 = make_frozen_campaign_env(tmp_path / "cc1", valid_agent_config, campaign_id="cmp-m2p11-cc1")
    shared_db = env1["reg_db"]
    op1: MockIndependentOperator = env1["operator"]
    op1.register_holdout_alias(
        canonical_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
        alias_label="mock-holdout-ckd-v2-equiv",
    )

    _, ho2, _, _, op2 = _make_frozen_in_shared_db(
        tmp_path / "cc2", valid_agent_config, "cmp-m2p11-cc2", shared_db=shared_db
    )
    auth1, _ = op1.issue_authorization(
        campaign_id="cmp-m2p11-cc1",
        handover=env1["handover"],
        synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
    )
    auth2, _ = op2.issue_authorization(
        campaign_id="cmp-m2p11-cc2",
        handover=ho2,
        synthetic_holdout_id="mock-holdout-ckd-v2-equiv",
    )
    assert auth1.allowance_key == auth2.allowance_key

    barrier = threading.Barrier(2)
    results: list[tuple[str, str]] = []
    lock = threading.Lock()

    def _reserve(cid: str, aid: str) -> None:
        r = CampaignRegistry(SqliteCampaignRegistry(shared_db))
        s = FinalApprovalService(config=valid_agent_config, campaign_registry=r)
        barrier.wait(timeout=10)
        try:
            s.reserve_final_evaluation(cid, authorization_id=aid)
            with lock:
                results.append(("ok", cid))
        except Exception as exc:
            with lock:
                results.append(("err", type(exc).__name__))

    t1 = threading.Thread(target=_reserve, args=("cmp-m2p11-cc1", auth1.authorization_id))
    t2 = threading.Thread(target=_reserve, args=("cmp-m2p11-cc2", auth2.authorization_id))
    t1.start()
    t2.start()
    t1.join(timeout=15)
    t2.join(timeout=15)
    assert sorted(r[0] for r in results) == ["err", "ok"]


def test_p11_001_historical_v1_5_unverified_allowance_preserved_and_ambiguous_fails_closed(
    tmp_path: Path, valid_agent_config
) -> None:
    """Covers #14 & #15: migrated v1.5.0 unverified allowances are preserved & fail closed without reset."""

    env1 = make_frozen_campaign_env(tmp_path / "m1", valid_agent_config, campaign_id="cmp-p11-v15-hist")
    shared_db = env1["reg_db"]
    auth1, _ = env1["operator"].issue_authorization(
        campaign_id="cmp-p11-v15-hist",
        handover=env1["handover"],
        synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
    )
    ev1 = MockFinalEvaluator(scenario=FinalEvaluatorScenario.PASS)
    env1["final_service"].execute_reserved_evaluation("cmp-p11-v15-hist", evaluator=ev1)

    _, ho2, _, svc2, op2 = _make_frozen_in_shared_db(
        tmp_path / "m2", valid_agent_config, "cmp-p11-v15-new", shared_db=shared_db
    )

    # Simulate legacy 1.5.0 DB containing unverified consumed historical holdout ID without v1.6 trusted lineage
    conn = sqlite3.connect(shared_db)
    conn.execute("UPDATE schema_metadata SET value = '1.5.0' WHERE key = 'schema_version';")
    conn.execute("DROP TABLE IF EXISTS synthetic_holdout_registry;")
    conn.execute("DROP TABLE IF EXISTS synthetic_holdout_aliases;")
    conn.execute("DROP TABLE IF EXISTS synthetic_final_execution_claims;")
    conn.execute("DROP TABLE IF EXISTS synthetic_final_quarantined_evidence;")
    conn.execute(
        "UPDATE synthetic_holdout_allowances SET synthetic_holdout_id = 'legacy-v1-unverified-holdout', canonical_holdout_id = NULL, synthetic_dataset_lineage = NULL, historical_unverified = 0;"
    )
    conn.commit()
    conn.close()

    # Re-open/migrate to 1.6.0: historical allowance MUST be preserved verbatim and flagged historical_unverified=1
    SqliteCampaignRegistry(shared_db).initialize()
    conn2 = sqlite3.connect(shared_db)
    conn2.row_factory = sqlite3.Row
    ver = conn2.execute("SELECT value FROM schema_metadata WHERE key = 'schema_version';").fetchone()[0]
    row = conn2.execute("SELECT * FROM synthetic_holdout_allowances;").fetchone()
    reg_cnt = conn2.execute("SELECT COUNT(*) FROM synthetic_holdout_registry;").fetchone()[0]
    conn2.close()
    assert ver == REGISTRY_SCHEMA_VERSION == "1.6.0"
    assert row is not None
    assert row["synthetic_holdout_id"] == "legacy-v1-unverified-holdout"
    assert row["allowance_status"] == "CONSUMED"
    assert row["canonical_holdout_id"] is None
    assert int(row["historical_unverified"]) == 1
    assert reg_cnt == 0  # No fabricated historical lineage

    # Both legacy label AND ambiguous default canonical ID on same dataset_fingerprint fail closed!
    with pytest.raises(FinalHoldoutRegistryError):
        op2.issue_authorization(
            campaign_id="cmp-p11-v15-new",
            handover=ho2,
            synthetic_holdout_id="legacy-v1-unverified-holdout",
        )
    with pytest.raises(FinalHoldoutRegistryError, match="Ambiguous historical unverified"):
        op2.issue_authorization(
            campaign_id="cmp-p11-v15-new",
            handover=ho2,
            synthetic_holdout_id=SYNTHETIC_HOLDOUT_ID_DEFAULT,
        )
