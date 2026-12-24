"""WP07 replaceable synthetic Trainer and Judge test doubles (mock-only).

Zero imports of unreleased Member 1 or Member 3 implementations.
Records invocation counts for replay and tracking-failure isolation verification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SyntheticTrainerDouble:
    """Deterministic synthetic Trainer double recording every invocation."""

    base_auroc: float = 0.80
    invocation_log: list[dict[str, Any]] = field(default_factory=list)
    fail_on_calls: set[int] = field(default_factory=set)

    @property
    def call_count(self) -> int:
        return len(self.invocation_log)

    def execute_synthetic(self, *, campaign_id: str, experiment_id: str, attempt: int, model_type: str) -> dict[str, Any]:
        idx = len(self.invocation_log) + 1
        self.invocation_log.append({
            "call_index": idx,
            "campaign_id": campaign_id,
            "experiment_id": experiment_id,
            "attempt": attempt,
            "model_type": model_type,
        })
        if idx in self.fail_on_calls:
            return {
                "execution_status": "FAILED",
                "metrics": None,
                "error_details": {"code": "SYNTHETIC_FAILURE", "message": "Injected synthetic trainer failure"},
            }
        score = round(min(0.95, self.base_auroc + 0.01 * (idx % 5)), 4)
        return {
            "execution_status": "SUCCESS",
            "cv_metrics": {"auroc": score, "average_precision": round(score - 0.08, 4), "brier_score": 0.17},
            "artifact_manifest": {"artifact_id": f"synth-art-{idx:03d}", "synthetic": True},
            "error_details": None,
        }


@dataclass
class SyntheticJudgeDouble:
    """Deterministic synthetic Judge double for acknowledgment, feedback & public result stubs."""

    mode: str = "APPROVE"  # APPROVE | REJECT | PENDING
    requests: list[dict[str, Any]] = field(default_factory=list)
    public_results: dict[str, dict[str, Any]] = field(default_factory=dict)

    def evaluate_validation_ack(self, *, campaign_id: str, candidate_id: str) -> dict[str, Any]:
        self.requests.append({"action": "ack", "campaign_id": campaign_id, "candidate_id": candidate_id})
        return {"campaign_id": campaign_id, "candidate_id": candidate_id, "verdict": self.mode, "synthetic": True}

    def get_public_final_result(self, *, campaign_id: str, frozen_id: str) -> dict[str, Any]:
        key = f"{campaign_id}:{frozen_id}"
        if key not in self.public_results:
            self.public_results[key] = {
                "campaign_id": campaign_id,
                "frozen_id": frozen_id,
                "public_decision": "SYNTHETIC_PASS" if self.mode == "APPROVE" else f"SYNTHETIC_{self.mode}",
                "evaluation_count": 1,
                "synthetic": True,
            }
        return self.public_results[key]
