# Mock Execution Protocol & Synthetic Artifact Limitations

## 1. Deterministic Synthetic Metric Generation (`agent/mocks/trainer.py`)

`MockTrainer` generates deterministic binary synthetic ground-truth labels `y_true` and predicted probabilities `y_prob` across 5 folds (500 synthetic sample rows, 250 synthetic patient IDs total, 50 patients / 100 rows per fold):

- Seeds per row are derived from `hashlib.sha256` over `serialize_canonical_json(request)` + `scenario` + `fold_idx` + `row_idx` (never Python's randomized `hash()`).
- From `(y_true, y_prob)`, standard metrics (`confusion_matrix`, `accuracy`, `precision`, `recall`, `specificity`, `f1`, `brier_score`), exact Mann-Whitney U `auroc`, step-function `average_precision`, and 10-bin `CalibrationSummary` (`ece <= mce + 1e-6`) are computed mathematically.
- `MockScenario.UNDEFINED_AUROC` generates single-class slices (`auroc=None`, `has_usable_optimization_score=False`) with finite defined `brier_score`.

## 2. Synthetic Artifact Placeholders (Non-Executable Only)

- `MockTrainer` constructs valid `ArtifactProvenance` and `ArtifactManifest` objects referencing deterministic fixture SHA-256 digests over JSON metadata descriptions.
- **No executable `.joblib` or pickle files are created or deserialized.**
- All `CandidateResult` instances carry explicit warnings: `"SYNTHETIC_METRIC_FIXTURE..."` and `"SYNTHETIC_ARTIFACT_FIXTURE_ONLY..."`.
- SHA-256 fixture hashes inside mock outputs are contract-shape metadata only and do not verify any binary file on disk.

## 3. Injectable Scenarios & Safe Errors

Supported `MockScenario` values: `pass`, `fail`, `inconclusive`, `trainer_failure`, `undefined_auroc`, `invalid_identity`, `unexpected_exception`. Unexpected exceptions in `AgentController` are redacted by `sanitize_exception_message()` so host file paths, tracebacks, and secret markers never leak into `StructuredError`.
