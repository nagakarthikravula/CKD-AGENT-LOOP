"""Deterministic internal synthetic policy evaluation utility (M3-A17).

Evaluates synthetic metric summaries against explicitly synthetic-marked configurations.
Does NOT issue official Judge verdicts, grant official evaluation eligibility,
or select/freeze a champion.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Any

from judge_foundation.errors import FoundationConfigError


SUPPORTED_POLICY_VERSION = "1.0.0-synthetic"
SUPPORTED_RULE_OPERATORS: frozenset[str] = frozenset({"ge", "gt", "le", "lt", "eq"})
SUPPORTED_BASELINE_OPERATORS: frozenset[str] = frozenset({"gt", "ge"})


class SyntheticPolicyOutcome(str, Enum):
    """Internal synthetic-only evaluation outcome labels."""

    SYNTHETIC_PASS = "SYNTHETIC_PASS"
    SYNTHETIC_FAIL = "SYNTHETIC_FAIL"
    SYNTHETIC_INCONCLUSIVE = "SYNTHETIC_INCONCLUSIVE"
    SYNTHETIC_NOT_APPLICABLE = "SYNTHETIC_NOT_APPLICABLE"


@dataclass(frozen=True)
class PolicyRule:
    rule_id: str
    metric: str
    operator: str
    threshold: float
    required: bool = True


@dataclass(frozen=True)
class BaselineComparisonRule:
    rule_id: str
    metric: str
    operator: str
    min_margin: float
    required: bool = True


@dataclass(frozen=True)
class SyntheticPolicyConfig:
    """Strict, explicitly synthetic policy configuration."""

    policy_id: str
    policy_version: str
    synthetic_only: bool
    require_integrity_pass: bool
    require_consistency_pass: bool
    rules: tuple[PolicyRule, ...]
    baseline_comparisons: tuple[BaselineComparisonRule, ...] = ()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SyntheticPolicyConfig":
        if not isinstance(data, dict):
            raise FoundationConfigError("Policy configuration must be a JSON/dict object")
        if data.get("synthetic_only") is not True:
            raise FoundationConfigError(
                "Policy configuration requires explicit synthetic_only=True marker",
                field_id="synthetic_only",
            )
        ver = data.get("policy_version")
        if ver != SUPPORTED_POLICY_VERSION:
            raise FoundationConfigError(
                f"Unsupported policy_version '{ver}' (expected '{SUPPORTED_POLICY_VERSION}')",
                field_id="policy_version",
            )
        pid = data.get("policy_id")
        if not isinstance(pid, str) or not pid.strip():
            raise FoundationConfigError("policy_id must be non-empty string", field_id="policy_id")

        req_int = data.get("require_integrity_pass")
        req_con = data.get("require_consistency_pass")
        if not isinstance(req_int, bool) or not isinstance(req_con, bool):
            raise FoundationConfigError("require_integrity_pass and require_consistency_pass must be booleans")

        raw_rules = data.get("rules")
        if not isinstance(raw_rules, list):
            raise FoundationConfigError("rules must be a list", field_id="rules")
        raw_base = data.get("baseline_comparisons", [])
        if not isinstance(raw_base, list):
            raise FoundationConfigError("baseline_comparisons must be a list", field_id="baseline_comparisons")

        seen_ids: set[str] = set()
        parsed_rules: list[PolicyRule] = []
        lower_bounds: dict[str, float] = {}
        upper_bounds: dict[str, float] = {}

        for item in raw_rules:
            if not isinstance(item, dict):
                raise FoundationConfigError("Each rule must be a dict")
            rid = item.get("rule_id")
            metric = item.get("metric")
            op = item.get("operator")
            th = item.get("threshold")
            req = item.get("required", True)
            if not isinstance(rid, str) or not rid.strip():
                raise FoundationConfigError("rule_id must be non-empty string")
            if rid in seen_ids:
                raise FoundationConfigError(f"Duplicate rule_id '{rid}'", field_id="rule_id")
            seen_ids.add(rid)
            if not isinstance(metric, str) or not metric.strip():
                raise FoundationConfigError("Rule metric must be non-empty string", field_id=rid)
            if op not in SUPPORTED_RULE_OPERATORS:
                raise FoundationConfigError(f"Unsupported operator '{op}'", field_id=rid)
            if isinstance(th, bool) or not isinstance(th, (int, float)) or not math.isfinite(float(th)):
                raise FoundationConfigError("Rule threshold must be finite numeric", field_id=rid)
            if not isinstance(req, bool):
                raise FoundationConfigError("Rule required flag must be boolean", field_id=rid)
            fth = float(th)
            if op in ("ge", "gt"):
                prev = lower_bounds.get(metric)
                lower_bounds[metric] = fth if prev is None else max(prev, fth)
            elif op in ("le", "lt"):
                prev = upper_bounds.get(metric)
                upper_bounds[metric] = fth if prev is None else min(prev, fth)
            else:
                lower_bounds[metric] = fth if metric not in lower_bounds else max(lower_bounds[metric], fth)
                upper_bounds[metric] = fth if metric not in upper_bounds else min(upper_bounds[metric], fth)

            parsed_rules.append(PolicyRule(rid, metric, op, fth, req))

        # Detect clear numeric range contradictions across bounds on the same metric
        for metric, lb in lower_bounds.items():
            if metric in upper_bounds and lb > upper_bounds[metric]:
                raise FoundationConfigError(
                    f"Contradictory bounds on metric '{metric}': lower={lb} > upper={upper_bounds[metric]}",
                    field_id=metric,
                )

        parsed_base: list[BaselineComparisonRule] = []
        for item in raw_base:
            if not isinstance(item, dict):
                raise FoundationConfigError("Each baseline comparison rule must be a dict")
            rid = item.get("rule_id")
            metric = item.get("metric")
            op = item.get("operator")
            margin = item.get("min_margin")
            req = item.get("required", True)
            if not isinstance(rid, str) or not rid.strip():
                raise FoundationConfigError("Baseline rule_id must be non-empty string")
            if rid in seen_ids:
                raise FoundationConfigError(f"Duplicate rule_id '{rid}'", field_id="rule_id")
            seen_ids.add(rid)
            if not isinstance(metric, str) or not metric.strip():
                raise FoundationConfigError("Baseline metric must be non-empty string", field_id=rid)
            if op not in SUPPORTED_BASELINE_OPERATORS:
                raise FoundationConfigError(f"Unsupported baseline operator '{op}'", field_id=rid)
            if isinstance(margin, bool) or not isinstance(margin, (int, float)) or not math.isfinite(float(margin)) or float(margin) < 0.0:
                raise FoundationConfigError("Baseline min_margin must be finite non-negative numeric", field_id=rid)
            if not isinstance(req, bool):
                raise FoundationConfigError("Baseline required flag must be boolean", field_id=rid)
            parsed_base.append(BaselineComparisonRule(rid, metric, op, float(margin), req))

        return cls(
            policy_id=pid,
            policy_version=ver,
            synthetic_only=True,
            require_integrity_pass=req_int,
            require_consistency_pass=req_con,
            rules=tuple(parsed_rules),
            baseline_comparisons=tuple(parsed_base),
        )


@dataclass(frozen=True)
class PolicyRuleResult:
    rule_id: str
    outcome: SyntheticPolicyOutcome
    required: bool
    reason: str


@dataclass(frozen=True)
class PolicyEvaluationResult:
    policy_id: str
    policy_version: str
    synthetic_only: bool
    overall_outcome: SyntheticPolicyOutcome
    rule_results: tuple[PolicyRuleResult, ...]
    official_judge_verdict: bool = False  # Explicit marker: never official Judge verdict


def _check_op(val: float, op: str, threshold: float) -> bool:
    if op == "ge":
        return val >= threshold
    if op == "gt":
        return val > threshold
    if op == "le":
        return val <= threshold
    if op == "lt":
        return val < threshold
    return val == threshold


def evaluate_synthetic_policy(
    config: SyntheticPolicyConfig,
    candidate_metrics: dict[str, Any],
    *,
    integrity_passed: bool,
    consistency_passed: bool,
    baseline_metrics: dict[str, Any] | None = None,
) -> PolicyEvaluationResult:
    """Evaluate synthetic metric summary deterministically with fail-closed aggregation."""
    if not config.synthetic_only or config.policy_version != SUPPORTED_POLICY_VERSION:
        raise FoundationConfigError("Policy configuration rejected at evaluation boundary")

    results: list[PolicyRuleResult] = []
    has_required_fail = False
    has_required_inconclusive = False
    has_evaluated_required = False

    if config.require_integrity_pass:
        has_evaluated_required = True
        if integrity_passed:
            results.append(PolicyRuleResult("prereq_integrity", SyntheticPolicyOutcome.SYNTHETIC_PASS, True, "Integrity prerequisite satisfied"))
        else:
            has_required_fail = True
            results.append(PolicyRuleResult("prereq_integrity", SyntheticPolicyOutcome.SYNTHETIC_FAIL, True, "Mandatory integrity prerequisite failed"))

    if config.require_consistency_pass:
        has_evaluated_required = True
        if consistency_passed:
            results.append(PolicyRuleResult("prereq_consistency", SyntheticPolicyOutcome.SYNTHETIC_PASS, True, "Metric consistency prerequisite satisfied"))
        else:
            has_required_fail = True
            results.append(PolicyRuleResult("prereq_consistency", SyntheticPolicyOutcome.SYNTHETIC_FAIL, True, "Mandatory consistency prerequisite failed"))

    # Evaluate rules deterministically sorted by rule_id
    for rule in sorted(config.rules, key=lambda r: r.rule_id):
        if rule.required:
            has_evaluated_required = True
        if rule.metric not in candidate_metrics or candidate_metrics[rule.metric] is None:
            outcome = SyntheticPolicyOutcome.SYNTHETIC_INCONCLUSIVE if rule.required else SyntheticPolicyOutcome.SYNTHETIC_NOT_APPLICABLE
            if rule.required:
                has_required_inconclusive = True
            results.append(PolicyRuleResult(rule.rule_id, outcome, rule.required, f"Metric '{rule.metric}' missing or undefined"))
            continue
        raw_v = candidate_metrics[rule.metric]
        if isinstance(raw_v, bool) or not isinstance(raw_v, (int, float)) or not math.isfinite(float(raw_v)):
            if rule.required:
                has_required_fail = True
            results.append(PolicyRuleResult(rule.rule_id, SyntheticPolicyOutcome.SYNTHETIC_FAIL, rule.required, f"Metric '{rule.metric}' invalid or non-finite"))
            continue
        fval = float(raw_v)
        if _check_op(fval, rule.operator, rule.threshold):
            results.append(PolicyRuleResult(rule.rule_id, SyntheticPolicyOutcome.SYNTHETIC_PASS, rule.required, f"Rule satisfied ({rule.metric} {rule.operator} {rule.threshold})"))
        else:
            if rule.required:
                has_required_fail = True
            results.append(PolicyRuleResult(rule.rule_id, SyntheticPolicyOutcome.SYNTHETIC_FAIL, rule.required, f"Threshold failure on '{rule.metric}'"))

    for brule in sorted(config.baseline_comparisons, key=lambda r: r.rule_id):
        if brule.required:
            has_evaluated_required = True
        c_val = candidate_metrics.get(brule.metric)
        b_val = baseline_metrics.get(brule.metric) if baseline_metrics is not None else None
        if c_val is None or b_val is None:
            if brule.required:
                has_required_inconclusive = True
            results.append(PolicyRuleResult(brule.rule_id, SyntheticPolicyOutcome.SYNTHETIC_INCONCLUSIVE, brule.required, f"Candidate or baseline '{brule.metric}' missing/undefined"))
            continue
        if (
            isinstance(c_val, bool) or not isinstance(c_val, (int, float)) or not math.isfinite(float(c_val))
            or isinstance(b_val, bool) or not isinstance(b_val, (int, float)) or not math.isfinite(float(b_val))
        ):
            if brule.required:
                has_required_fail = True
            results.append(PolicyRuleResult(brule.rule_id, SyntheticPolicyOutcome.SYNTHETIC_FAIL, brule.required, f"Non-finite baseline comparison input for '{brule.metric}'"))
            continue
        delta = float(c_val) - float(b_val)
        passed_cmp = (delta > brule.min_margin) if brule.operator == "gt" else (delta >= brule.min_margin)
        if passed_cmp:
            results.append(PolicyRuleResult(brule.rule_id, SyntheticPolicyOutcome.SYNTHETIC_PASS, brule.required, f"Candidate exceeded synthetic baseline margin on '{brule.metric}'"))
        else:
            if brule.required:
                has_required_fail = True
            results.append(PolicyRuleResult(brule.rule_id, SyntheticPolicyOutcome.SYNTHETIC_FAIL, brule.required, f"Baseline comparison margin not met on '{brule.metric}'"))

    # Precedence: SYNTHETIC_FAIL > SYNTHETIC_INCONCLUSIVE > SYNTHETIC_PASS > SYNTHETIC_NOT_APPLICABLE
    if has_required_fail:
        overall = SyntheticPolicyOutcome.SYNTHETIC_FAIL
    elif has_required_inconclusive:
        overall = SyntheticPolicyOutcome.SYNTHETIC_INCONCLUSIVE
    elif has_evaluated_required:
        overall = SyntheticPolicyOutcome.SYNTHETIC_PASS
    else:
        overall = SyntheticPolicyOutcome.SYNTHETIC_NOT_APPLICABLE

    return PolicyEvaluationResult(
        policy_id=config.policy_id,
        policy_version=config.policy_version,
        synthetic_only=True,
        overall_outcome=overall,
        rule_results=tuple(results),
        official_judge_verdict=False,
    )
