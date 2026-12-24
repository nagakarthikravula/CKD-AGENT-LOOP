from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any, Literal, Optional
import urllib.error
from urllib.parse import urlparse
import urllib.request

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.models.entities import ClinicalObservation, Patient, ResearchPrediction, User
from app.repositories.audit_repository import AuditEventRepository
from app.research_model.evaluator import (
    BundleIntegrityError,
    evaluate_published_bundle,
    get_bundle_health,
)
from app.research_model.risk_classification import (
    PRIMARY_RESEARCH_MODEL_IDENTITY,
    RISK_BAND_CONFIG_VERSION,
    classify_research_risk,
    validate_probability,
)
from app.schemas.persistence import AuditEventCreate
from app.services.assessment_service import get_assessment_or_404

EXPECTED_PUBLISHED_BUNDLE_SHA256 = (
    "3bbb3e014c32760deb9cfe18b405c77d9f201d46daf201285ea02fffd01a4102"
)

PUBLISHED_MODEL_23_FEATURES: tuple[str, ...] = (
    "age_years",
    "sex_male",
    "bun_mg_dl",
    "serum_albumin_g_dl",
    "bmi_kg_m2",
    "hba1c_pct",
    "glucose_mg_dl",
    "potassium_mmol_l",
    "sodium_mmol_l",
    "uric_acid_mg_dl",
    "systolic_bp_mmhg",
    "diastolic_bp_mmhg",
    "hypertension_history",
    "diabetes_history",
    "serum_creatinine_mg_dl",
    "urine_albumin_ug_ml",
    "urine_creatinine_mg_dl",
    "egfr_ml_min_1_73m2",
    "uacr_mg_g",
    "kidney_marker_abnormal",
    "month",
    "egfr_change_from_baseline",
    "egfr_decline_pct",
)


class ResearchModelStatusResponse(BaseModel):
    available: bool
    connectivity: Literal["CONNECTED", "UNREACHABLE", "DISABLED", "HASH_MISMATCH"]
    classification: str = "SYNTHETIC_RESEARCH_INFERENCE_ONLY"
    judge_approved: bool = False
    clinically_validated: bool = False
    approved_clinical_model_available: bool = False
    model_family: str = "GradientBoostingClassifier (55 trees) + LogisticRegression"
    primary_model_identity: str = PRIMARY_RESEARCH_MODEL_IDENTITY
    risk_band_version: str = RISK_BAND_CONFIG_VERSION
    bundle_identity: Optional[str] = None
    bundle_sha256: Optional[str] = None
    target: str = "simulated_decline_5pct_12m"
    feature_count: int = 23
    inference_url: str
    last_verified_at_utc: str
    notice: str


class ResearchPredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    urine_albumin_ug_ml: Optional[float] = Field(default=None, ge=0, le=20000)
    urine_creatinine_mg_dl: Optional[float] = Field(default=None, ge=1, le=1000)
    month: Optional[Literal[0, 6, 12]] = None
    egfr_change_from_baseline: Optional[float] = Field(default=None, ge=-150, le=150)


class ResearchReadinessResponse(BaseModel):
    assessment_id: str
    patient_id: str
    patient_code: str
    is_synthetic_patient: bool
    eligible_for_research_inference: bool
    research_model_available: bool
    stale_source: bool = False
    source_digest: Optional[str] = None
    missing_inputs: list[str]
    mapped_inputs: dict[str, Any]
    source_observation_ids: list[str]
    feature_count: int = 23
    classification: str = "SYNTHETIC_RESEARCH_INFERENCE_ONLY"
    notice: str


class ResearchPredictionResultResponse(BaseModel):
    research_prediction_id: Optional[str] = None
    prediction_executed: bool
    reused_persisted: bool = False
    execution_mode: str = "SYNTHETIC_RESEARCH_INFERENCE_ONLY"
    judge_approved: bool = False
    clinically_validated: bool = False
    assessment_id: str
    patient_id: str
    patient_code: str
    target: str
    horizon_months: int
    model_family: str
    model_bundle_identity: str
    model_bundle_sha256: str
    feature_contract_version: str = "published_gh_pages_v1"
    source_digest: Optional[str] = None
    gradient_boosting_probability: float
    gradient_boosting_class: int
    logistic_regression_probability: float
    logistic_regression_class: int
    primary_model_identity: str = PRIMARY_RESEARCH_MODEL_IDENTITY
    primary_model_probability: float
    prediction_score_percent: float
    risk_category: Literal["Low Risk", "Moderate Risk", "High Risk"]
    risk_band_code: Literal["LOW", "MODERATE", "HIGH"]
    risk_band_version: str = RISK_BAND_CONFIG_VERSION
    derived_features: dict[str, Any]
    source_observation_ids: list[str]
    assessment_cutoff_at: datetime
    predicted_at_utc: str
    limitations: str


def _http_get_json(url: str, timeout: float = 2.0) -> dict[str, Any]:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_post_json(url: str, payload: dict[str, Any], timeout: float = 4.0) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _is_embedded_mode(url: str) -> bool:
    return url.strip().startswith("embedded://")


def _validate_localhost_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ApiError(
            status_code=400,
            code="UNSAFE_RESEARCH_INFERENCE_URL",
            message="External research inference URLs are restricted to localhost.",
        )


def get_research_model_status() -> ResearchModelStatusResponse:
    now_iso = datetime.now(timezone.utc).isoformat()
    base_url = settings.research_inference_url.rstrip("/")
    if not settings.research_inference_enabled:
        return ResearchModelStatusResponse(
            available=False,
            connectivity="DISABLED",
            inference_url=base_url,
            last_verified_at_utc=now_iso,
            notice="Synthetic research inference is disabled by configuration.",
        )

    if _is_embedded_mode(base_url):
        try:
            health = get_bundle_health()
            return ResearchModelStatusResponse(
                available=True,
                connectivity="CONNECTED",
                bundle_identity=str(health["bundle_title"]),
                bundle_sha256=str(health["published_bundle_sha256"]),
                target=str(health["target"]),
                feature_count=int(health["feature_count"]),
                inference_url=base_url,
                last_verified_at_utc=now_iso,
                notice=(
                    "SYNTHETIC RESEARCH INFERENCE ONLY · NOT JUDGE-APPROVED · "
                    "NOT CLINICALLY VALIDATED · NOT INTENDED FOR DIAGNOSIS OR TREATMENT."
                ),
            )
        except BundleIntegrityError as exc:
            return ResearchModelStatusResponse(
                available=False,
                connectivity="HASH_MISMATCH",
                inference_url=base_url,
                last_verified_at_utc=now_iso,
                notice=f"Published research bundle failed integrity verification: {exc}",
            )

    try:
        _validate_localhost_url(base_url)
        health = _http_get_json(f"{base_url}/api/health", timeout=2.0)
        contract = _http_get_json(f"{base_url}/api/published-contract", timeout=2.0)
        sha = str(health.get("published_bundle_sha256") or "")
        if not health.get("published_bundle_available") or sha != EXPECTED_PUBLISHED_BUNDLE_SHA256:
            return ResearchModelStatusResponse(
                available=False,
                connectivity="HASH_MISMATCH",
                bundle_identity=contract.get("bundle_title"),
                bundle_sha256=sha or None,
                inference_url=base_url,
                last_verified_at_utc=now_iso,
                notice="Published research bundle failed SHA-256 verification.",
            )
        return ResearchModelStatusResponse(
            available=True,
            connectivity="CONNECTED",
            bundle_identity=str(contract.get("bundle_title") or "CKD-AGENT-LOOP Published POC Bundle"),
            bundle_sha256=sha,
            target=str(contract.get("target") or "simulated_decline_5pct_12m"),
            feature_count=int(contract.get("feature_count") or 23),
            inference_url=base_url,
            last_verified_at_utc=now_iso,
            notice=(
                "SYNTHETIC RESEARCH INFERENCE ONLY · NOT JUDGE-APPROVED · "
                "NOT CLINICALLY VALIDATED · NOT INTENDED FOR DIAGNOSIS OR TREATMENT."
            ),
        )
    except Exception:
        return ResearchModelStatusResponse(
            available=False,
            connectivity="UNREACHABLE",
            inference_url=base_url,
            last_verified_at_utc=now_iso,
            notice="Published synthetic research inference service is currently unreachable.",
        )


def _compute_egfr_2021(scr: float, age: float, sex: str) -> float:
    is_female = sex.lower() == "female"
    kappa = 0.7 if is_female else 0.9
    alpha = -0.241 if is_female else -0.302
    sex_factor = 1.012 if is_female else 1.0
    ratio = max(0.05, scr) / kappa
    return (
        142.0
        * (min(ratio, 1.0) ** alpha)
        * (max(ratio, 1.0) ** -1.200)
        * (0.9938 ** age)
        * sex_factor
    )


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def prepare_published_model_inputs(
    session: Session,
    *,
    assessment_id: str,
    overrides: Optional[ResearchPredictRequest] = None,
) -> ResearchReadinessResponse:
    assessment = get_assessment_or_404(session, assessment_id)
    patient = session.get(Patient, assessment.patient_id)
    if patient is None:
        raise ApiError(status_code=404, code="PATIENT_NOT_FOUND", message="Patient record not found.")

    if not patient.is_synthetic or not assessment.is_synthetic:
        raise ApiError(
            status_code=403,
            code="NON_SYNTHETIC_PATIENT_REJECTED",
            message="Synthetic research inference is strictly restricted to verified synthetic patient records.",
        )

    return evaluate_patient_research_readiness(
        session,
        patient=patient,
        cutoff_utc=_to_utc(assessment.assessment_cutoff_at),
        assessment_id=assessment.id,
        raw_selected_ids_json=getattr(assessment, "selected_observation_ids_json", None),
        overrides=overrides,
    )


def evaluate_patient_research_readiness(
    session: Session,
    *,
    patient: Patient,
    cutoff_utc: datetime,
    assessment_id: str = "preparation",
    raw_selected_ids_json: Optional[str] = None,
    overrides: Optional[ResearchPredictRequest] = None,
) -> ResearchReadinessResponse:
    if not patient.is_synthetic:
        raise ApiError(
            status_code=403,
            code="NON_SYNTHETIC_PATIENT_REJECTED",
            message="Synthetic research inference is strictly restricted to verified synthetic patient records.",
        )

    obs_rows = list(
        session.scalars(
            select(ClinicalObservation)
            .where(
                ClinicalObservation.patient_id == patient.id,
                ClinicalObservation.observed_at <= cutoff_utc,
                ClinicalObservation.is_missing.is_(False),
                ClinicalObservation.numeric_value.is_not(None),
            )
            .order_by(
                ClinicalObservation.observed_at.desc(),
                ClinicalObservation.created_at.desc(),
                ClinicalObservation.id.desc(),
            )
        ).all()
    )

    latest_by_type: dict[str, ClinicalObservation] = {}
    earliest_by_type: dict[str, ClinicalObservation] = {}
    for row in obs_rows:
        if row.observation_type not in latest_by_type:
            latest_by_type[row.observation_type] = row
        earliest_by_type[row.observation_type] = row

    missing: list[str] = []
    mapped: dict[str, Any] = {"patient_id": patient.patient_code}
    source_ids: list[str] = []

    if patient.synthetic_age_years is None:
        missing.append("Age (years)")
    else:
        mapped["age_years"] = float(patient.synthetic_age_years)

    if patient.synthetic_sex in ("FEMALE", "MALE"):
        mapped["sex"] = patient.synthetic_sex.lower()
    else:
        missing.append("Sex (Female or Male)")

    if patient.hypertension_history == "YES":
        mapped["hypertension_history"] = 1
    elif patient.hypertension_history == "NO":
        mapped["hypertension_history"] = 0
    else:
        missing.append("Hypertension History (Yes or No)")

    if patient.diabetes_history == "YES":
        mapped["diabetes_history"] = 1
    elif patient.diabetes_history == "NO":
        mapped["diabetes_history"] = 0
    else:
        missing.append("Diabetes History (Yes or No)")

    obs_field_map: list[tuple[tuple[str, ...], str, str]] = [
        (("serum_creatinine",), "serum_creatinine_mg_dl", "Serum Creatinine (mg/dL)"),
        (("blood_urea_nitrogen", "bun"), "bun_mg_dl", "Blood Urea Nitrogen (BUN) (mg/dL)"),
        (("serum_albumin",), "serum_albumin_g_dl", "Serum Albumin (g/dL)"),
        (("bmi",), "bmi_kg_m2", "Body Mass Index (BMI) (kg/m2)"),
        (("hba1c",), "hba1c_pct", "HbA1c (%)"),
        (("blood_glucose", "glucose"), "glucose_mg_dl", "Blood Glucose (mg/dL)"),
        (("potassium",), "potassium_mmol_l", "Serum Potassium (mmol/L)"),
        (("sodium",), "sodium_mmol_l", "Serum Sodium (mmol/L)"),
        (("uric_acid",), "uric_acid_mg_dl", "Uric Acid (mg/dL)"),
        (("systolic_bp",), "systolic_bp_mmhg", "Systolic Blood Pressure (mmHg)"),
        (("diastolic_bp",), "diastolic_bp_mmhg", "Diastolic Blood Pressure (mmHg)"),
    ]
    for cat_keys, model_key, readable_label in obs_field_map:
        obs = next((latest_by_type.get(k) for k in cat_keys if latest_by_type.get(k) is not None), None)
        if obs is None or obs.numeric_value is None:
            missing.append(readable_label)
        else:
            mapped[model_key] = float(obs.numeric_value)
            source_ids.append(obs.id)

    # Urine Albumin & Urine Creatinine: prefer explicit overrides, then direct measurements, then UACR fallback
    if overrides and overrides.urine_albumin_ug_ml is not None:
        mapped["urine_albumin_ug_ml"] = float(overrides.urine_albumin_ug_ml)
    elif latest_by_type.get("urine_albumin") is not None and latest_by_type["urine_albumin"].numeric_value is not None:
        ua_obs = latest_by_type["urine_albumin"]
        mapped["urine_albumin_ug_ml"] = float(ua_obs.numeric_value)
        source_ids.append(ua_obs.id)
    else:
        uacr_obs = latest_by_type.get("uacr")
        if uacr_obs is not None and uacr_obs.numeric_value is not None:
            mapped["urine_albumin_ug_ml"] = float(uacr_obs.numeric_value)
            mapped["urine_creatinine_mg_dl"] = 100.0
            source_ids.append(uacr_obs.id)
        else:
            missing.append("Urine Albumin (ug/mL) or UACR (mg/g)")

    if "urine_creatinine_mg_dl" not in mapped:
        if overrides and overrides.urine_creatinine_mg_dl is not None:
            mapped["urine_creatinine_mg_dl"] = float(overrides.urine_creatinine_mg_dl)
        elif latest_by_type.get("urine_creatinine") is not None and latest_by_type["urine_creatinine"].numeric_value is not None:
            ucr_obs = latest_by_type["urine_creatinine"]
            mapped["urine_creatinine_mg_dl"] = float(ucr_obs.numeric_value)
            source_ids.append(ucr_obs.id)
        else:
            missing.append("Urine Creatinine (mg/dL)")

    # Landmark month & eGFR change from baseline
    if overrides and overrides.month is not None:
        mapped["month"] = int(overrides.month)
    else:
        earliest_scr = earliest_by_type.get("serum_creatinine")
        latest_scr = latest_by_type.get("serum_creatinine")
        if earliest_scr and latest_scr:
            span_days = (_to_utc(latest_scr.observed_at) - _to_utc(earliest_scr.observed_at)).days
            if span_days >= 270:
                mapped["month"] = 12
            elif span_days >= 90:
                mapped["month"] = 6
            else:
                mapped["month"] = 0
        else:
            mapped["month"] = 0

    if overrides and overrides.egfr_change_from_baseline is not None:
        mapped["egfr_change_from_baseline"] = float(overrides.egfr_change_from_baseline)
    elif mapped.get("month") == 0:
        mapped["egfr_change_from_baseline"] = 0.0
    else:
        earliest_egfr = earliest_by_type.get("egfr")
        latest_egfr = latest_by_type.get("egfr")
        if earliest_egfr and latest_egfr and earliest_egfr.numeric_value and latest_egfr.numeric_value:
            mapped["egfr_change_from_baseline"] = round(
                float(latest_egfr.numeric_value) - float(earliest_egfr.numeric_value), 4
            )
        elif (
            "age_years" in mapped
            and "sex" in mapped
            and earliest_by_type.get("serum_creatinine")
            and latest_by_type.get("serum_creatinine")
        ):
            e0 = _compute_egfr_2021(
                float(earliest_by_type["serum_creatinine"].numeric_value or 1.0),
                mapped["age_years"],
                mapped["sex"],
            )
            e1 = _compute_egfr_2021(
                float(latest_by_type["serum_creatinine"].numeric_value or 1.0),
                mapped["age_years"],
                mapped["sex"],
            )
            mapped["egfr_change_from_baseline"] = round(e1 - e0, 4)
        else:
            mapped["egfr_change_from_baseline"] = 0.0

    unique_source_ids = sorted(set(source_ids))
    stale_source = False
    if raw_selected_ids_json:
        try:
            frozen_ids = set(json.loads(raw_selected_ids_json))
            if frozen_ids and not set(unique_source_ids).issubset(frozen_ids):
                stale_source = True
        except Exception:
            pass

    digest_payload = json.dumps(
        {
            "assessment_id": assessment_id,
            "cutoff": cutoff_utc.isoformat(),
            "mapped_inputs": mapped,
            "source_observation_ids": unique_source_ids,
        },
        sort_keys=True,
    ).encode("utf-8")
    source_digest = hashlib.sha256(digest_payload).hexdigest()

    status_resp = get_research_model_status()
    eligible = len(missing) == 0 and status_resp.available and not stale_source
    if stale_source:
        notice = "Patient observations changed after assessment snapshot preparation; create a new assessment to refresh source records."
    elif len(missing) == 0:
        notice = "All 23 published-model features are mapped and ready for synthetic research inference."
    else:
        notice = f"Missing required inputs for published model: {', '.join(missing)}."

    return ResearchReadinessResponse(
        assessment_id=assessment_id,
        patient_id=patient.id,
        patient_code=patient.patient_code,
        is_synthetic_patient=patient.is_synthetic,
        eligible_for_research_inference=eligible,
        research_model_available=status_resp.available,
        stale_source=stale_source,
        source_digest=source_digest,
        missing_inputs=missing,
        mapped_inputs=mapped,
        source_observation_ids=unique_source_ids,
        notice=notice,
    )


def _to_result_response(
    record: ResearchPrediction,
    *,
    patient_code: str,
    reused_persisted: bool = False,
) -> ResearchPredictionResultResponse:
    band_code: Literal["LOW", "MODERATE", "HIGH"] = (
        "LOW"
        if record.risk_category == "Low Risk"
        else ("MODERATE" if record.risk_category == "Moderate Risk" else "HIGH")
    )
    return ResearchPredictionResultResponse(
        research_prediction_id=record.id,
        prediction_executed=True,
        reused_persisted=reused_persisted,
        assessment_id=record.assessment_id,
        patient_id=record.patient_id,
        patient_code=patient_code,
        target=record.prediction_target,
        horizon_months=record.prediction_horizon_months,
        model_family=record.model_family,
        model_bundle_identity=record.model_bundle_identity,
        model_bundle_sha256=record.model_bundle_sha256,
        feature_contract_version=record.feature_contract_version,
        source_digest=record.source_digest,
        gradient_boosting_probability=record.gradient_boosting_probability,
        gradient_boosting_class=record.gradient_boosting_class,
        logistic_regression_probability=record.logistic_regression_probability,
        logistic_regression_class=record.logistic_regression_class,
        primary_model_identity=record.primary_model_identity,
        primary_model_probability=record.primary_model_probability,
        prediction_score_percent=record.prediction_score_percent,
        risk_category=record.risk_category,  # type: ignore[arg-type]
        risk_band_code=band_code,
        risk_band_version=record.risk_band_version,
        derived_features=json.loads(record.derived_features_json),
        source_observation_ids=json.loads(record.source_observation_ids_json),
        assessment_cutoff_at=record.assessment_cutoff_at,
        predicted_at_utc=_to_utc(record.executed_at).isoformat(),
        limitations=record.limitations,
    )


def get_persisted_research_prediction(
    session: Session,
    *,
    assessment_id: str,
) -> Optional[ResearchPredictionResultResponse]:
    assessment = get_assessment_or_404(session, assessment_id)
    patient = session.get(Patient, assessment.patient_id)
    if patient is None:
        return None
    record = session.scalar(
        select(ResearchPrediction)
        .where(ResearchPrediction.assessment_id == assessment.id)
        .order_by(ResearchPrediction.executed_at.desc())
        .limit(1)
    )
    if record is None:
        return None
    return _to_result_response(record, patient_code=patient.patient_code, reused_persisted=True)


def execute_research_prediction(
    session: Session,
    *,
    assessment_id: str,
    staff_user: User,
    payload: Optional[ResearchPredictRequest] = None,
    request_id: Optional[str] = None,
) -> ResearchPredictionResultResponse:
    readiness = prepare_published_model_inputs(
        session, assessment_id=assessment_id, overrides=payload
    )
    if not readiness.research_model_available:
        raise ApiError(
            status_code=503,
            code="RESEARCH_MODEL_UNAVAILABLE",
            message="Published synthetic research inference service is unavailable.",
        )
    if readiness.stale_source:
        raise ApiError(
            status_code=409,
            code="STALE_ASSESSMENT_SOURCE",
            message="Patient observations changed after assessment snapshot preparation; create a new assessment.",
        )
    if readiness.missing_inputs:
        raise ApiError(
            status_code=422,
            code="RESEARCH_INPUTS_INCOMPLETE",
            message=f"Cannot run research prediction; missing inputs: {', '.join(readiness.missing_inputs)}",
        )

    assessment = get_assessment_or_404(session, assessment_id)

    # Idempotently reuse persisted research prediction if source_digest and bundle match
    if readiness.source_digest:
        existing = session.scalar(
            select(ResearchPrediction).where(
                ResearchPrediction.assessment_id == assessment.id,
                ResearchPrediction.source_digest == readiness.source_digest,
                ResearchPrediction.model_bundle_sha256 == EXPECTED_PUBLISHED_BUNDLE_SHA256,
            )
        )
        if existing is not None:
            return _to_result_response(
                existing,
                patient_code=readiness.patient_code,
                reused_persisted=True,
            )

    base_url = settings.research_inference_url.rstrip("/")
    if _is_embedded_mode(base_url):
        try:
            pred_raw = evaluate_published_bundle(readiness.mapped_inputs)
        except BundleIntegrityError as exc:
            raise ApiError(
                status_code=503,
                code="RESEARCH_MODEL_UNAVAILABLE",
                message=f"Published research bundle integrity error: {exc}",
            ) from exc
    else:
        _validate_localhost_url(base_url)
        try:
            pred_raw = _http_post_json(f"{base_url}/api/predict-published", readiness.mapped_inputs)
        except urllib.error.HTTPError as exc:
            raise ApiError(
                status_code=502,
                code="RESEARCH_INFERENCE_REJECTED",
                message=f"Published inference service rejected input ({exc.code}).",
            ) from exc
        except Exception as exc:
            raise ApiError(
                status_code=503,
                code="RESEARCH_INFERENCE_FAILED",
                message="Failed to reach published synthetic research inference service.",
            ) from exc

    try:
        gb_prob = validate_probability(pred_raw.get("gradient_boosting_probability"))
        lr_prob = validate_probability(pred_raw.get("logistic_regression_probability"))
        _band_code, risk_label, score_pct = classify_research_risk(gb_prob)
    except ValueError as exc:
        raise ApiError(
            status_code=502,
            code="INVALID_RESEARCH_OUTPUT",
            message=f"Published inference returned invalid probability values: {exc}",
        ) from exc

    bundle_sha = str(pred_raw["model_bundle_sha256"])
    if bundle_sha != EXPECTED_PUBLISHED_BUNDLE_SHA256:
        raise ApiError(
            status_code=503,
            code="RESEARCH_BUNDLE_HASH_MISMATCH",
            message="Published model bundle SHA-256 verification failed.",
        )

    limitations_text = (
        "SYNTHETIC RESEARCH INFERENCE ONLY · NOT JUDGE-APPROVED · "
        "NOT CLINICALLY VALIDATED · NOT INTENDED FOR DIAGNOSIS OR TREATMENT. "
        + str(pred_raw.get("limitations") or "")
    )
    executed_at_dt = datetime.now(timezone.utc)
    record = ResearchPrediction(
        assessment_id=assessment.id,
        patient_id=readiness.patient_id,
        executed_by_user_id=staff_user.id,
        model_bundle_identity=str(pred_raw["model_bundle_identity"]),
        model_bundle_sha256=bundle_sha,
        model_family=str(pred_raw["model_family"]),
        feature_contract_version="published_gh_pages_v1",
        feature_snapshot_json=json.dumps(
            pred_raw.get("feature_vector") or readiness.mapped_inputs, sort_keys=True
        ),
        derived_features_json=json.dumps(pred_raw["derived_features"], sort_keys=True),
        source_observation_ids_json=json.dumps(readiness.source_observation_ids),
        source_digest=readiness.source_digest or "",
        gradient_boosting_probability=gb_prob,
        gradient_boosting_class=int(pred_raw["gradient_boosting_class"]),
        logistic_regression_probability=lr_prob,
        logistic_regression_class=int(pred_raw["logistic_regression_class"]),
        primary_model_identity=PRIMARY_RESEARCH_MODEL_IDENTITY,
        primary_model_probability=gb_prob,
        prediction_score_percent=score_pct,
        risk_category=risk_label,
        risk_band_version=RISK_BAND_CONFIG_VERSION,
        prediction_target=str(pred_raw["target"]),
        prediction_horizon_months=int(pred_raw["horizon_months"]),
        classification="SYNTHETIC_RESEARCH_INFERENCE_ONLY",
        limitations=limitations_text,
        assessment_cutoff_at=assessment.assessment_cutoff_at,
        executed_at=executed_at_dt,
    )
    session.add(record)
    session.flush()

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="RESEARCH_PREDICTION_EXECUTED",
            entity_type="assessment",
            entity_id=assessment.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=(
                f"Synthetic research inference persisted ({record.id}) for {readiness.patient_code}: "
                f"GBDT={gb_prob:.4f}, LR={lr_prob:.4f}, bundle={bundle_sha[:12]}."
            ),
        )
    )
    session.commit()

    return _to_result_response(record, patient_code=readiness.patient_code, reused_persisted=False)
