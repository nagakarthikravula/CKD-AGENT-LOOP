"""Deterministic, side-effect-free Phase 10 champion ranking with full metric precision."""

from __future__ import annotations

import math
from typing import Sequence

from agent.errors import SelectionEvidenceError
from agent.registry_models import ExperimentCategory, LogicalExperimentState
from agent.selection.models import (
    CandidateEligibilityDecision,
    RankedCandidateEntry,
    SELECTION_POLICY_VERSION,
    SelectionCandidateEvidence,
    SelectionMetricEvidence,
    SelectionRationale,
    canonical_json_sha256,
)


def _metric_sort_key(cand: SelectionCandidateEvidence) -> tuple[Any, ...]:
    """Build exact 6-criterion total-order key preserving full stored float precision.

    Ranking order (Section 24-25):
      1. Higher pooled development OOF AUROC (primary required)
      2. Higher development average precision (defined > None)
      3. Lower development Brier score (defined > None; None != 0.0)
      4. Higher development recall (defined > None)
      5. Lower population std of fold AUROC (defined > None)
      6. Lexicographically ascending experiment_id
    """

    m = cand.metrics
    if m is None or not math.isfinite(m.oof_auroc):
        raise SelectionEvidenceError(
            f"Candidate {cand.experiment_id!r} cannot be ranked without finite pooled OOF AUROC"
        )
    for field_name in ("average_precision", "brier_score", "recall", "fold_auroc_std"):
        val = getattr(m, field_name)
        if val is not None and not math.isfinite(val):
            raise SelectionEvidenceError(
                f"Candidate {cand.experiment_id!r} has non-finite {field_name}"
            )

    ap_key = (0, -float(m.average_precision)) if m.average_precision is not None else (1, 0.0)
    brier_key = (0, float(m.brier_score)) if m.brier_score is not None else (1, 0.0)
    recall_key = (0, -float(m.recall)) if m.recall is not None else (1, 0.0)
    std_key = (0, float(m.fold_auroc_std)) if m.fold_auroc_std is not None else (1, 0.0)

    return (
        -float(m.oof_auroc),
        ap_key,
        brier_key,
        recall_key,
        std_key,
        cand.experiment_id,
    )


def _describe_winning_criterion(
    winner: SelectionCandidateEvidence,
    runner_up: SelectionCandidateEvidence | None,
) -> str:
    if runner_up is None:
        return "SINGLE_ELIGIBLE_CANDIDATE"
    wm = winner.metrics
    rm = runner_up.metrics
    assert wm is not None and rm is not None
    if float(wm.oof_auroc) != float(rm.oof_auroc):
        return "PRIMARY_OOF_AUROC"
    if (wm.average_precision is None) != (rm.average_precision is None) or (
        wm.average_precision is not None
        and rm.average_precision is not None
        and float(wm.average_precision) != float(rm.average_precision)
    ):
        return "AVERAGE_PRECISION"
    if (wm.brier_score is None) != (rm.brier_score is None) or (
        wm.brier_score is not None
        and rm.brier_score is not None
        and float(wm.brier_score) != float(rm.brier_score)
    ):
        return "BRIER_SCORE"
    if (wm.recall is None) != (rm.recall is None) or (
        wm.recall is not None
        and rm.recall is not None
        and float(wm.recall) != float(rm.recall)
    ):
        return "RECALL"
    if (wm.fold_auroc_std is None) != (rm.fold_auroc_std is None) or (
        wm.fold_auroc_std is not None
        and rm.fold_auroc_std is not None
        and float(wm.fold_auroc_std) != float(rm.fold_auroc_std)
    ):
        return "FOLD_AUROC_STD"
    return "LEXICOGRAPHIC_EXPERIMENT_ID"


def _describe_pair_tie_break(
    a: SelectionCandidateEvidence,
    b: SelectionCandidateEvidence | None,
) -> str:
    if b is None:
        return "LOWEST_RANK"
    return _describe_winning_criterion(a, b)


def rank_eligible_candidates(
    candidates: Sequence[SelectionCandidateEvidence],
) -> tuple[RankedCandidateEntry, ...]:
    """Deterministically rank eligible optimized candidates without side effects or tolerance rounding."""

    if not candidates:
        return ()

    seen_ids: set[str] = set()
    validated_cands: list[SelectionCandidateEvidence] = []
    for c in candidates:
        if c.model_type == "dummy_prior" or c.category == ExperimentCategory.BASELINE:
            raise SelectionEvidenceError(
                f"Baseline candidate {c.experiment_id!r} must never enter ranking"
            )
        if c.logical_state != LogicalExperimentState.SUCCEEDED:
            raise SelectionEvidenceError(
                f"Unsuccessful candidate {c.experiment_id!r} cannot enter ranking"
            )
        if c.experiment_id in seen_ids:
            raise SelectionEvidenceError(f"Duplicate candidate {c.experiment_id!r} in ranking input")
        seen_ids.add(c.experiment_id)
        _metric_sort_key(c)  # validates finite metrics strictly
        validated_cands.append(c)

    ordered = sorted(validated_cands, key=_metric_sort_key)
    ranked: list[RankedCandidateEntry] = []
    for idx, cand in enumerate(ordered):
        nxt = ordered[idx + 1] if idx + 1 < len(ordered) else None
        criterion = (
            _describe_winning_criterion(cand, nxt)
            if idx == 0
            else _describe_pair_tie_break(cand, nxt)
        )
        assert cand.metrics is not None
        ranked.append(
            RankedCandidateEntry(
                rank=idx + 1,
                experiment_id=cand.experiment_id,
                model_type=cand.model_type,
                attempt=cand.attempt,
                artifact_id=cand.artifact_id,
                artifact_sha256=cand.artifact_sha256,
                provenance_sha256=cand.provenance_sha256,
                metrics=cand.metrics,
                tie_break_criterion=criterion,
            )
        )
    return tuple(ranked)


def build_selection_rationale(
    *,
    ranked_candidates: tuple[RankedCandidateEntry, ...],
    excluded_decisions: tuple[CandidateEligibilityDecision, ...],
    evidence_set_id: str,
    handover_digest: str,
) -> SelectionRationale:
    """Build deterministic non-LLM structured selection rationale and SHA-256 digest."""

    selected = ranked_candidates[0] if ranked_candidates else None
    ordered_ids = tuple(entry.experiment_id for entry in ranked_candidates)
    sorted_excluded = tuple(sorted(excluded_decisions, key=lambda d: d.experiment_id))
    tie_criterion = (
        selected.tie_break_criterion if selected is not None else "NO_ELIGIBLE_CANDIDATES"
    )
    selected_metrics: SelectionMetricEvidence | None = (
        selected.metrics if selected is not None else None
    )
    preimage = {
        "selection_policy_version": SELECTION_POLICY_VERSION,
        "ordered_eligible_experiment_ids": list(ordered_ids),
        "selected_experiment_id": selected.experiment_id if selected is not None else None,
        "selected_metrics": selected_metrics.model_dump(mode="json") if selected_metrics is not None else None,
        "tie_break_criterion": tie_criterion,
        "excluded_candidates": [d.model_dump(mode="json") for d in sorted_excluded],
        "evidence_set_id": evidence_set_id,
        "handover_digest": handover_digest,
    }
    digest = canonical_json_sha256(preimage)
    return SelectionRationale(
        selection_policy_version=SELECTION_POLICY_VERSION,
        ordered_eligible_experiment_ids=ordered_ids,
        selected_experiment_id=selected.experiment_id if selected is not None else None,
        selected_metrics=selected_metrics,
        tie_break_criterion=tie_criterion,
        excluded_candidates=sorted_excluded,
        evidence_set_id=evidence_set_id,
        handover_digest=handover_digest,
        rationale_digest=digest,
    )
