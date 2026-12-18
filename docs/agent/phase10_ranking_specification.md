# Phase 10 Deterministic Ranking Specification

- **Implementation**: `agent/selection/ranking.py` (`rank_eligible_candidates`, `build_selection_rationale`)
- **Eligible input invariant**: Accepts only eligible non-baseline `ExperimentCategory.OPTIMIZED` candidates in `LogicalExperimentState.SUCCEEDED` with finite `metrics.oof_auroc`. Supplying a `BASELINE` or `dummy_prior` candidate, missing `metrics`, or non-finite values raises `SelectionEvidenceError`.

## 1. Six-Criterion Lexicographic Total Order

Candidates are sorted strictly using full stored IEEE-754 `float` precision. Provisional metric consistency tolerance (`1e-6`) is **never** applied to candidate ranking.

| Priority | Criterion | Direction / Rule | Tie-Break Criterion Token |
|---:|---|---|---|
| 1 | `metrics.oof_auroc` | Higher is better (`-float(oof_auroc)`) | `PRIMARY_OOF_AUROC` |
| 2 | `metrics.average_precision` | Defined `> None`; higher is better (`(0, -val)` vs `(1, 0.0)`) | `AVERAGE_PRECISION` |
| 3 | `metrics.brier_score` | Defined `> None`; lower is better (`(0, val)` vs `(1, 0.0)`) | `BRIER_SCORE` |
| 4 | `metrics.recall` | Defined `> None`; higher is better (`(0, -val)` vs `(1, 0.0)`) | `RECALL` |
| 5 | `metrics.fold_auroc_std` | Defined `> None`; lower is better (`(0, val)` vs `(1, 0.0)`) | `FOLD_AUROC_STD` |
| 6 | `experiment_id` | Ascending UTF-8 lexicographic string order | `LEXICOGRAPHIC_EXPERIMENT_ID` |

Single-eligible-candidate selections record `tie_break_criterion = "SINGLE_ELIGIBLE_CANDIDATE"`.

## 2. Explicit Missing-Metric Handling (`None != 0.0`)

Because Brier score (`0.0` best) and fold AUROC std (`0.0` zero variance) minimize toward zero, missing values (`None`) must **never** coerce to `0.0`. Every optional secondary metric uses a two-tuple key `(is_missing_rank, value_key)` where `is_missing_rank = 0` for defined finite floats and `1` for `None`, guaranteeing defined metrics always rank strictly ahead of `None`.

## 3. Permutation Invariance & Selection Rationale

Because `_metric_sort_key` forms a strict total order on unique candidate `experiment_id`s, `rank_eligible_candidates` is invariant to input ordering permutations.

`build_selection_rationale` produces a canonical `SelectionRationale` containing:

- `ordered_eligible_experiment_ids`
- `selected_experiment_id` and `selected_metrics`
- `tie_break_criterion` explaining the decisive comparison against the runner-up (or single candidate)
- `excluded_candidates` sorted deterministically by `experiment_id`
- `rationale_digest` (canonical sorted-key SHA-256 over the rationale payload)
