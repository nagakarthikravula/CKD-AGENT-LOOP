"""Shared test helpers for Phase 11 synthetic independent final approval tests."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from agent.config import AgentConfig
from agent.final_approval.service import FinalApprovalService
from agent.mocks.final_operator import MockIndependentOperator
from agent.mocks.selection_judge import MockSelectionJudge
from agent.registry import CampaignRegistry
from tests.agent.phase10_helpers import make_closed_handover_env


def sha256_hex(tag: str) -> str:
    return hashlib.sha256(tag.encode("utf-8")).hexdigest()


def make_frozen_campaign_env(
    tmp_path: Path,
    valid_agent_config: AgentConfig,
    *,
    campaign_id: str = "camp-p11-001",
    steps: int = 4,
    all_candidates_fail: bool = False,
) -> dict[str, Any]:
    """Create closed, evidence-certified, and optionally champion-frozen campaign environment."""

    env = make_closed_handover_env(
        tmp_path,
        valid_agent_config,
        campaign_id=campaign_id,
        steps=steps,
    )
    reg: CampaignRegistry = env["registry"]
    sel_svc = env["service"]
    handover = env["handover"]
    ctrl = env["controller"]
    try:
        snap = sel_svc.build_selection_snapshot(handover)
        sel_svc.create_evaluation_plan(handover)
        judge = MockSelectionJudge()
        for idx, cand in enumerate(snap.optimized_candidates):
            scenario = (
                "fail"
                if all_candidates_fail
                else ("eligible_pass" if idx == 0 else "fail")
            )
            fb = judge.evaluate_candidate(
                snapshot=snap,
                candidate=cand,
                scenario=scenario,
                eval_suffix=f"p11-{idx:03d}",
            )
            sel_svc.ingest_synthetic_feedback(handover, fb)
        sel_svc.close_synthetic_evidence_set(handover)
        sel_dec = sel_svc.select_champion(handover)
        freeze = None
        if not all_candidates_fail:
            freeze, _ = sel_svc.freeze_champion(handover)
    finally:
        ctrl.close()

    final_svc = FinalApprovalService(config=valid_agent_config, campaign_registry=reg)
    operator = MockIndependentOperator(
        config=valid_agent_config,
        campaign_registry=reg,
        operator_id="mock-operator-m3-001",
    )
    return {
        **env,
        "snapshot": snap,
        "selection": sel_dec,
        "freeze": freeze,
        "final_service": final_svc,
        "operator": operator,
    }
