"""Deterministic synthetic Mock Trainer implementing TrainerPort for Phase 4."""

from __future__ import annotations

import math
from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Mapping

from agent.mock_contracts import (
    SYNTHETIC_DATASET_SHA256,
    SYNTHETIC_DEV_PATIENT_COUNT,
    SYNTHETIC_DEV_SAMPLE_COUNT,
    SYNTHETIC_SPLIT_MANIFEST_SHA256,
    MockScenario,
)
from shared.constants import (
    AUTHORIZED_V2_PREDICTORS,
    CALIBRATION_METHOD,
    CV_FOLDS,
    DATASET_VERSION,
    DECISION_THRESHOLD,
    EVALUATION_PROTOCOL_VERSION,
    FEATURE_BUNDLE,
    FEATURE_SCHEMA_VERSION,
    INITIAL_TRUSTED_RUNTIME_N_JOBS,
    PREPROCESSING_PROFILE,
    RANDOM_SEED,
    SCHEMA_VERSION,
    TRAINING_PROTOCOL_VERSION,
)
from shared.hyperparameters import validate_initial_agent_search_parameters
from shared.schemas import (
    ArtifactManifest,
    ArtifactProvenance,
    CandidateResult,
    ErrorCode,
    ErrorStage,
    ExperimentRequest,
    FoldMetrics,
    MetricsReport,
    StructuredError,
    build_cv_summary,
    revalidate_experiment_request,
    serialize_canonical_json,
)
from shared.validators import build_artifact_uri


def _default_active_hyperparameters(model_type: str) -> dict[str, Any]:
    if model_type == "dummy_prior":
        return {"strategy": "prior"}
    if model_type == "logistic_regression":
        return {"C": 1.0, "penalty": "l2", "class_weight": None}
    if model_type == "random_forest":
        return {
            "n_estimators": 150,
            "max_depth": 8,
            "min_samples_split": 4,
            "min_samples_leaf": 2,
            "max_features": "sqrt",
            "class_weight": None,
        }
    if model_type == "xgboost":
        return {
            "n_estimators": 150,
            "max_depth": 3,
            "learning_rate": 0.1,
            "subsample": 0.85,
            "colsample_bytree": 0.85,
            "min_child_weight": 1,
            "reg_lambda": 1.0,
            "scale_pos_weight": 1,
        }
    raise ValueError(f"Unsupported model_type: {model_type!r}")


def _resolve_production_hyperparameters(
    model_type: str,
    requested_hp: Mapping[str, Any],
    *,
    trusted_n_jobs: int,
) -> dict[str, Any]:
    req = dict(requested_hp)
    if model_type == "dummy_prior":
        return {"strategy": "prior"}
    if model_type == "logistic_regression":
        return {
            **req,
            "solver": "liblinear",
            "max_iter": 2000,
            "random_state": RANDOM_SEED,
        }
    if model_type == "random_forest":
        return {
            **req,
            "n_jobs": trusted_n_jobs,
            "random_state": RANDOM_SEED,
            "bootstrap": True,
        }
    if model_type == "xgboost":
        return {
            **req,
            "n_jobs": trusted_n_jobs,
            "random_state": RANDOM_SEED,
            "tree_method": "hist",
            "eval_metric": "logloss",
            "objective": "binary:logistic",
            "device": "cpu",
            "gamma": 0,
            "reg_alpha": 0,
        }
    raise ValueError(f"Unsupported model_type: {model_type!r}")


def build_synthetic_experiment_request(
    *,
    campaign_id: str = "camp-mock-ckd-001",
    run_id: str = "run-mock-session-001",
    experiment_id: str = "exp-mock-logreg-0001",
    attempt: int = 1,
    model_type: str = "logistic_regression",
    hyperparameters: Mapping[str, Any] | None = None,
    optuna_trial_number: int | None = None,
) -> ExperimentRequest:
    """Deterministic factory building a V4-compliant synthetic ExperimentRequest."""

    hp = (
        _default_active_hyperparameters(model_type)
        if hyperparameters is None
        else dict(hyperparameters)
    )
    validate_initial_agent_search_parameters(model_type, hp, require_complete=True)

    return ExperimentRequest.model_validate({
        "schema_version": SCHEMA_VERSION,
        "campaign_id": campaign_id.lower(),
        "run_id": run_id,
        "experiment_id": experiment_id.lower(),
        "attempt": attempt,
        "model_type": model_type,
        "hyperparameters": hp,
        "dataset_version": DATASET_VERSION,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "dataset_fingerprint": SYNTHETIC_DATASET_SHA256,
        "split_manifest_id": SYNTHETIC_SPLIT_MANIFEST_SHA256,
        "feature_bundle": FEATURE_BUNDLE,
        "random_seed": RANDOM_SEED,
        "cv_folds": CV_FOLDS,
        "preprocessing_profile": PREPROCESSING_PROFILE,
        "calibration_method": CALIBRATION_METHOD,
        "decision_threshold": DECISION_THRESHOLD,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "optuna_trial_number": optuna_trial_number,
        "parent_mlflow_run_id": None,
    })


def _compute_auroc_from_scores(y_true: list[int], y_prob: list[float]) -> float | None:
    pos_scores = [p for y, p in zip(y_true, y_prob) if y == 1]
    neg_scores = [p for y, p in zip(y_true, y_prob) if y == 0]
    if not pos_scores or not neg_scores:
        return None
    wins = 0.0
    for ps in pos_scores:
        for ns in neg_scores:
            if ps > ns:
                wins += 1.0
            elif ps == ns:
                wins += 0.5
    return wins / (len(pos_scores) * len(neg_scores))


def _compute_average_precision_from_scores(
    y_true: list[int], y_prob: list[float]
) -> float | None:
    total_pos = sum(y_true)
    if total_pos == 0:
        return None
    ranked = sorted(zip(y_prob, y_true), key=lambda pair: (-pair[0], -pair[1]))
    tp = 0
    precision_sum = 0.0
    for idx, (_score, label) in enumerate(ranked, start=1):
        if label == 1:
            tp += 1
            precision_sum += tp / idx
    return precision_sum / total_pos


def _compute_calibration_ece_mce(
    y_true: list[int], y_prob: list[float], num_bins: int = 10
) -> tuple[float, float]:
    n = len(y_true)
    ece = 0.0
    mce = 0.0
    for b in range(num_bins):
        low = b / num_bins
        high = (b + 1) / num_bins
        in_bin = [
            (yt, yp)
            for yt, yp in zip(y_true, y_prob)
            if (low <= yp <= high if b == num_bins - 1 else low <= yp < high)
        ]
        if not in_bin:
            continue
        acc = sum(yt for yt, _ in in_bin) / len(in_bin)
        conf = sum(yp for _, yp in in_bin) / len(in_bin)
        gap = abs(acc - conf)
        ece += (len(in_bin) / n) * gap
        if gap > mce:
            mce = gap
    return ece, mce


def _build_metrics_from_predictions(
    *,
    y_true: list[int],
    y_prob: list[float],
    scope: str,
    fold_index: int | None,
    include_calibration: bool,
) -> dict[str, Any]:
    n = len(y_true)
    tn = fp = fn = tp = 0
    sq_err = 0.0
    for yt, yp in zip(y_true, y_prob):
        pred = 1 if yp >= DECISION_THRESHOLD else 0
        if yt == 1 and pred == 1:
            tp += 1
        elif yt == 0 and pred == 0:
            tn += 1
        elif yt == 0 and pred == 1:
            fp += 1
        else:
            fn += 1
        sq_err += (yp - yt) ** 2

    pos = tp + fn
    neg = tn + fp
    accuracy = (tp + tn) / n
    precision = tp / (tp + fp) if (tp + fp) > 0 else None
    recall = tp / pos if pos > 0 else None
    specificity = tn / neg if neg > 0 else None
    f1 = (2 * tp) / (2 * tp + fp + fn) if (2 * tp + fp + fn) > 0 else None
    auroc = _compute_auroc_from_scores(y_true, y_prob)
    ap = _compute_average_precision_from_scores(y_true, y_prob)
    brier = sq_err / n

    reasons: dict[str, str] = {}
    if auroc is None:
        reasons["auroc"] = "AUROC undefined on synthetic single-class evaluation slice."
    if ap is None:
        reasons["average_precision"] = "Average precision undefined with zero synthetic positives."
    if precision is None:
        reasons["precision"] = "Precision undefined with zero predicted positives."
    if recall is None:
        reasons["recall"] = "Recall undefined with zero positive labels."
    if specificity is None:
        reasons["specificity"] = "Specificity undefined with zero negative labels."
    if f1 is None:
        reasons["f1"] = "F1 undefined when 2*TP + FP + FN == 0."

    calibration_summary = None
    if include_calibration:
        ece, mce = _compute_calibration_ece_mce(y_true, y_prob, num_bins=10)
        calibration_summary = {
            "method": CALIBRATION_METHOD,
            "num_bins": 10,
            "expected_calibration_error": ece,
            "maximum_calibration_error": mce,
            "calibration_slope": None,
            "calibration_intercept": None,
        }

    return {
        "evaluation_scope": scope,
        "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
        "fold_index": fold_index,
        "sample_count": n,
        "positive_count": pos,
        "negative_count": neg,
        "decision_threshold": DECISION_THRESHOLD,
        "auroc": auroc,
        "average_precision": ap,
        "accuracy": accuracy,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "specificity": specificity,
        "brier_score": brier,
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "calibration_summary": calibration_summary,
        "undefined_metric_reasons": reasons,
    }


class MockTrainer:
    """Deterministic Phase 4 mock implementing TrainerPort without model training or ML imports."""

    def __init__(
        self,
        *,
        trusted_n_jobs: int = INITIAL_TRUSTED_RUNTIME_N_JOBS,
        scenario: MockScenario = MockScenario.PASS,
    ) -> None:
        self.trusted_n_jobs = trusted_n_jobs
        self.scenario = scenario
        self._last_provenance: dict[tuple[str, str, int], ArtifactProvenance] = {}

    def get_last_provenance(self, request: ExperimentRequest) -> ArtifactProvenance | None:
        return self._last_provenance.get(request.execution_identity)

    def _deterministic_seed_bytes(self, request: ExperimentRequest) -> bytes:
        canonical = serialize_canonical_json(request)
        return hashlib.sha256(f"{canonical}|{self.scenario.value}".encode("utf-8")).digest()

    def _synthetic_quality_signal(self, request: ExperimentRequest) -> float:
        """Return a deterministic synthetic separation signal in [0.40, 0.94] from model & HPs.

        Used only to give Phase 7 synthetic Optuna optimization a smooth, mathematically
        consistent landscape derived from synthetic predictions (zero clinical meaning).
        """

        model = request.model_type.value
        hp = dict(request.hyperparameters)
        if model == "logistic_regression":
            c_val = float(hp.get("C", 1.0))
            log_dist = abs(math.log10(max(c_val, 1e-6)) - math.log10(0.6))
            pen_bonus = 0.04 if hp.get("penalty") == "l2" else 0.0
            cw_bonus = 0.03 if hp.get("class_weight") == "balanced" else 0.0
            score = 0.72 - 0.14 * min(log_dist, 1.5) + pen_bonus + cw_bonus
        elif model == "random_forest":
            n_est = int(hp.get("n_estimators", 150))
            depth = int(hp.get("max_depth", 8))
            leaf = int(hp.get("min_samples_leaf", 2))
            split = int(hp.get("min_samples_split", 4))
            mf_bonus = 0.03 if hp.get("max_features") == "sqrt" else 0.01
            score = (
                0.78
                - 0.03 * abs(depth - 8) / 4.0
                - 0.02 * abs(n_est - 200) / 50.0
                - 0.015 * abs(leaf - 2)
                - 0.008 * abs(split - 4)
                + mf_bonus
            )
        elif model == "xgboost":
            lr = float(hp.get("learning_rate", 0.1))
            depth = int(hp.get("max_depth", 3))
            sub = float(hp.get("subsample", 0.85))
            col = float(hp.get("colsample_bytree", 0.85))
            reg = float(hp.get("reg_lambda", 1.0))
            n_est = int(hp.get("n_estimators", 150))
            score = (
                0.86
                - 0.12 * abs(math.log10(max(lr, 1e-6)) - math.log10(0.08))
                - 0.035 * abs(depth - 4)
                - 0.04 * abs(sub - 0.85)
                - 0.04 * abs(col - 0.85)
                - 0.025 * abs(math.log10(max(reg, 1e-6)) - 0.0)
                - 0.015 * abs(n_est - 200) / 50.0
            )
        else:
            score = 0.50
        return max(0.35, min(0.94, score))

    def _prediction_seed_bytes(self, request: ExperimentRequest) -> bytes:
        canonical_spec = json.dumps(
            {
                "model_type": request.model_type.value,
                "hyperparameters": dict(request.hyperparameters),
                "dataset_fingerprint": request.dataset_fingerprint,
                "split_manifest_id": request.split_manifest_id,
                "scenario": self.scenario.value,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical_spec.encode("utf-8")).digest()

    def _generate_synthetic_fold_predictions(
        self,
        request: ExperimentRequest,
        seed_bytes: bytes,
    ) -> list[tuple[list[int], list[float]]]:
        """Generate reproducible synthetic (y_true, y_prob) across 5 folds using SHA-256."""

        pred_seed = self._prediction_seed_bytes(request)
        fold_size = SYNTHETIC_DEV_SAMPLE_COUNT // CV_FOLDS  # 100 samples/fold
        is_dummy = request.model_type.value == "dummy_prior"
        single_class = self.scenario == MockScenario.UNDEFINED_AUROC
        quality = self._synthetic_quality_signal(request)
        folds: list[tuple[list[int], list[float]]] = []
        for fold_idx in range(CV_FOLDS):
            y_true: list[int] = []
            y_prob: list[float] = []
            for row_idx in range(fold_size):
                row_digest = hashlib.sha256(
                    pred_seed + f"|{fold_idx}|{row_idx}".encode("utf-8")
                ).digest()
                noise = (row_digest[0] + (row_digest[1] / 256.0)) / 256.0  # in [0, 1)
                if single_class:
                    yt = 0
                    yp = 0.08 + 0.14 * noise
                elif is_dummy:
                    yt = 1 if (row_idx % 4 == 0) else 0
                    yp = 0.25
                else:
                    yt = 1 if (row_idx % 4 == 0) else 0
                    if self.scenario == MockScenario.FAIL:
                        # Weak synthetic separation for FAIL demo
                        base = 0.42 if yt == 1 else 0.40
                        spread = 0.28
                    else:
                        pos_center = 0.50 + 0.20 * quality
                        neg_center = 0.46 - 0.18 * quality
                        base = pos_center if yt == 1 else neg_center
                        spread = 0.82 - 0.24 * quality
                    yp = min(0.98, max(0.02, base + (noise - 0.5) * spread))
                y_true.append(yt)
                y_prob.append(yp)
            folds.append((y_true, y_prob))
        return folds

    def train_candidate(self, request: ExperimentRequest) -> CandidateResult:
        """Deterministically execute a synthetic ExperimentRequest (never trains real ML models)."""

        request = revalidate_experiment_request(request)

        if self.scenario == MockScenario.UNEXPECTED_EXCEPTION:
            raise RuntimeError("Synthetic host crash at C:\\private\\restricted_eval.csv")

        if self.scenario in (
            MockScenario.TRAINER_FAILURE,
            MockScenario.TRANSIENT_TRAINING_FAILURE,
        ):
            is_transient = self.scenario == MockScenario.TRANSIENT_TRAINING_FAILURE
            detail_code = (
                "MOCK_TRANSIENT_TRAINING_FAILURE"
                if is_transient
                else "MOCK_TRAINING_FAILURE"
            )
            failure_msg = (
                "Simulated unambiguous synthetic transient Trainer failure scenario."
                if is_transient
                else "Simulated deterministic Trainer failure scenario (synthetic)."
            )
            return CandidateResult.model_validate({
                "schema_version": SCHEMA_VERSION,
                "campaign_id": request.campaign_id,
                "run_id": request.run_id,
                "experiment_id": request.experiment_id,
                "attempt": request.attempt,
                "status": "FAILED",
                "model_type": request.model_type.value,
                "hyperparameters": dict(request.hyperparameters),
                "resolved_hyperparameters": None,
                "dataset_version": request.dataset_version,
                "feature_schema_version": request.feature_schema_version,
                "dataset_fingerprint": request.dataset_fingerprint,
                "split_manifest_id": request.split_manifest_id,
                "feature_bundle": request.feature_bundle,
                "preprocessing_profile": request.preprocessing_profile,
                "calibration_method": request.calibration_method,
                "decision_threshold": request.decision_threshold,
                "evaluation_protocol_version": request.evaluation_protocol_version,
                "cv_metrics": None,
                "fold_metrics": None,
                "cv_summary": None,
                "validation_metrics": None,
                "artifact_manifest": None,
                "mlflow_run_id": None,
                "optuna_trial_number": request.optuna_trial_number,
                "parent_mlflow_run_id": request.parent_mlflow_run_id,
                "duration_seconds": 0.05,
                "warnings": [
                    "SYNTHETIC_MOCK_FAILURE: Deterministic simulated Trainer failure."
                ],
                "error_details": StructuredError(
                    error_code=ErrorCode.TRAINING_FAILED,
                    stage=ErrorStage.TRAINING,
                    message=failure_msg,
                    retryable=True,
                    safe_context={
                        "campaign_id": request.campaign_id,
                        "experiment_id": request.experiment_id,
                        "attempt": request.attempt,
                        "model_type": request.model_type.value,
                        "error_detail_code": detail_code,
                    },
                ).model_dump(mode="json"),
            })

        seed_bytes = self._deterministic_seed_bytes(request)
        fold_preds = self._generate_synthetic_fold_predictions(request, seed_bytes)

        fold_payloads: list[dict[str, Any]] = []
        oof_true: list[int] = []
        oof_prob: list[float] = []
        patients_per_fold = SYNTHETIC_DEV_PATIENT_COUNT // CV_FOLDS  # 50
        eval_samples_per_fold = SYNTHETIC_DEV_SAMPLE_COUNT // CV_FOLDS  # 100
        for idx, (yt, yp) in enumerate(fold_preds):
            oof_true.extend(yt)
            oof_prob.extend(yp)
            fold_report = _build_metrics_from_predictions(
                y_true=yt,
                y_prob=yp,
                scope="development_cv_fold",
                fold_index=idx,
                include_calibration=False,
            )
            fold_payloads.append({
                "fold_index": idx,
                "train_sample_count": SYNTHETIC_DEV_SAMPLE_COUNT - eval_samples_per_fold,
                "eval_sample_count": eval_samples_per_fold,
                "train_patient_count": SYNTHETIC_DEV_PATIENT_COUNT - patients_per_fold,
                "eval_patient_count": patients_per_fold,
                "patient_overlap_count": 0,
                "metrics": fold_report,
            })

        pooled_payload = _build_metrics_from_predictions(
            y_true=oof_true,
            y_prob=oof_prob,
            scope="development_cv_oof",
            fold_index=None,
            include_calibration=True,
        )
        fold_models = [FoldMetrics.model_validate(item) for item in fold_payloads]
        summary_payload = build_cv_summary(fold_models).model_dump(mode="json")

        res_hp = _resolve_production_hyperparameters(
            request.model_type.value,
            request.hyperparameters,
            trusted_n_jobs=self.trusted_n_jobs,
        )
        exp_id_out = (
            f"{request.experiment_id}-mismatch"
            if self.scenario == MockScenario.INVALID_IDENTITY
            else request.experiment_id
        )
        short_hex = hashlib.sha256(seed_bytes).hexdigest()[:12]
        artifact_id = f"mock-art-{short_hex}-a{request.attempt:03d}"
        fold_fingerprint = hashlib.sha256(b"fold_fp|" + seed_bytes).hexdigest()
        placeholder_bytes = json.dumps(
            {
                "artifact_id": artifact_id,
                "synthetic_placeholder_only": True,
                "note": "No executable joblib/pickle binary created.",
            },
            sort_keys=True,
        ).encode("utf-8")
        artifact_sha256 = hashlib.sha256(placeholder_bytes).hexdigest()
        git_commit = "910b0b9"
        created_at = datetime(2026, 12, 16, 8, 0, 0, tzinfo=timezone.utc)

        provenance = ArtifactProvenance.model_validate({
            "schema_version": SCHEMA_VERSION,
            "campaign_id": request.campaign_id,
            "run_id": request.run_id,
            "experiment_id": exp_id_out,
            "attempt": request.attempt,
            "artifact_id": artifact_id,
            "dataset_version": request.dataset_version,
            "dataset_fingerprint": request.dataset_fingerprint,
            "split_manifest_id": request.split_manifest_id,
            "fold_fingerprint": fold_fingerprint,
            "feature_schema_version": request.feature_schema_version,
            "feature_bundle": request.feature_bundle,
            "authorized_feature_names": list(AUTHORIZED_V2_PREDICTORS),
            "transformed_feature_metadata": {
                "input_feature_count": 37,
                "output_feature_count": 42,
                "dropped_constant_features": ["months_since_last_visit"],
                "missing_indicator_features": ["egfr_change_12m"],
                "categorical_encoding": "SYNTHETIC_ONE_HOT_PLACEHOLDER",
                "scaler_policy": "SYNTHETIC_SCALER_PLACEHOLDER",
                "pipeline_steps": ["selector", "preprocessor", "estimator"],
            },
            "model_type": request.model_type.value,
            "requested_hyperparameters": dict(request.hyperparameters),
            "resolved_hyperparameters": res_hp,
            "preprocessing_profile": PREPROCESSING_PROFILE,
            "calibration_method": CALIBRATION_METHOD,
            "decision_threshold": DECISION_THRESHOLD,
            "random_seed": RANDOM_SEED,
            "cv_folds": CV_FOLDS,
            "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
            "training_protocol_version": TRAINING_PROTOCOL_VERSION,
            "dependency_versions": {
                "python": "3.11.9",
                "scikit_learn": "mock-not-loaded",
            },
            "git_commit": git_commit,
            "created_at_utc": created_at,
        })
        prov_sha256 = hashlib.sha256(
            serialize_canonical_json(provenance).encode("utf-8")
        ).hexdigest()

        manifest = ArtifactManifest.model_validate({
            "schema_version": SCHEMA_VERSION,
            "campaign_id": request.campaign_id,
            "run_id": request.run_id,
            "experiment_id": exp_id_out,
            "attempt": request.attempt,
            "artifact_id": artifact_id,
            "artifact_uri": build_artifact_uri(
                campaign_id=request.campaign_id,
                experiment_id=exp_id_out,
                attempt=request.attempt,
                filename="pipeline.joblib",
            ),
            "manifest_uri": build_artifact_uri(
                campaign_id=request.campaign_id,
                experiment_id=exp_id_out,
                attempt=request.attempt,
                filename="manifest.json",
            ),
            "provenance_uri": build_artifact_uri(
                campaign_id=request.campaign_id,
                experiment_id=exp_id_out,
                attempt=request.attempt,
                filename="provenance.json",
            ),
            "serialization_format": "joblib",
            "artifact_sha256": artifact_sha256,
            "artifact_size_bytes": len(placeholder_bytes),
            "provenance_sha256": prov_sha256,
            "model_type": request.model_type.value,
            "dataset_fingerprint": request.dataset_fingerprint,
            "split_manifest_id": request.split_manifest_id,
            "evaluation_protocol_version": EVALUATION_PROTOCOL_VERSION,
            "training_protocol_version": TRAINING_PROTOCOL_VERSION,
            "created_at_utc": created_at,
        })

        self._last_provenance[request.execution_identity] = provenance

        return CandidateResult.model_validate({
            "schema_version": SCHEMA_VERSION,
            "campaign_id": request.campaign_id,
            "run_id": request.run_id,
            "experiment_id": exp_id_out,
            "attempt": request.attempt,
            "status": "SUCCESS",
            "model_type": request.model_type.value,
            "hyperparameters": dict(request.hyperparameters),
            "resolved_hyperparameters": res_hp,
            "dataset_version": request.dataset_version,
            "feature_schema_version": request.feature_schema_version,
            "dataset_fingerprint": request.dataset_fingerprint,
            "split_manifest_id": request.split_manifest_id,
            "feature_bundle": request.feature_bundle,
            "preprocessing_profile": request.preprocessing_profile,
            "calibration_method": request.calibration_method,
            "decision_threshold": request.decision_threshold,
            "evaluation_protocol_version": request.evaluation_protocol_version,
            "cv_metrics": pooled_payload,
            "fold_metrics": fold_payloads,
            "cv_summary": summary_payload,
            "validation_metrics": None,
            "artifact_manifest": manifest.model_dump(mode="json"),
            "mlflow_run_id": f"mock_mlflow_{short_hex}",
            "optuna_trial_number": request.optuna_trial_number,
            "parent_mlflow_run_id": request.parent_mlflow_run_id,
            "duration_seconds": 0.12,
            "warnings": [
                "SYNTHETIC_METRIC_FIXTURE: Computed from deterministic synthetic predictions only.",
                "SYNTHETIC_ARTIFACT_FIXTURE_ONLY: No real model binary was trained or written.",
            ],
            "error_details": None,
        })
