from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from typing import Any, Literal, Optional
import urllib.error
import urllib.request

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import ApiError
from app.models.entities import ClinicalObservation, Patient, User
from app.repositories.audit_repository import AuditEventRepository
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
    missing_inputs: list[str]
    mapped_inputs: dict[str, Any]
    source_observation_ids: list[str]
    feature_count: int = 23
    classification: str = "SYNTHETIC_RESEARCH_INFERENCE_ONLY"
    notice: str


class ResearchPredictionResultResponse(BaseModel):
    prediction_executed: bool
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
    gradient_boosting_probability: float
    gradient_boosting_class: int
    logistic_regression_probability: float
    logistic_regression_class: int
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

    try:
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
            notice="Published synthetic research inference service (port 8780) is currently unreachable.",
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

    cutoff_utc = _to_utc(assessment.assessment_cutoff_at)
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
        missing.append("age_years")
    else:
        mapped["age_years"] = float(patient.synthetic_age_years)

    if patient.synthetic_sex in ("FEMALE", "MALE"):
        mapped["sex"] = patient.synthetic_sex.lower()
    else:
        missing.append("sex (must be FEMALE or MALE)")

    if patient.hypertension_history == "YES":
        mapped["hypertension_history"] = 1
    elif patient.hypertension_history == "NO":
        mapped["hypertension_history"] = 0
    else:
        missing.append("hypertension_history (YES/NO required; currently UNKNOWN)")

    if patient.diabetes_history == "YES":
        mapped["diabetes_history"] = 1
    elif patient.diabetes_history == "NO":
        mapped["diabetes_history"] = 0
    else:
        missing.append("diabetes_history (YES/NO required; currently UNKNOWN)")

    obs_field_map: list[tuple[tuple[str, ...], str]] = [
        (("serum_creatinine",), "serum_creatinine_mg_dl"),
        (("blood_urea_nitrogen", "bun"), "bun_mg_dl"),
        (("serum_albumin",), "serum_albumin_g_dl"),
        (("bmi",), "bmi_kg_m2"),
        (("hba1c",), "hba1c_pct"),
        (("blood_glucose", "glucose"), "glucose_mg_dl"),
        (("potassium",), "potassium_mmol_l"),
        (("sodium",), "sodium_mmol_l"),
        (("uric_acid",), "uric_acid_mg_dl"),
        (("systolic_bp",), "systolic_bp_mmhg"),
        (("diastolic_bp",), "diastolic_bp_mmhg"),
    ]
    for cat_keys, model_key in obs_field_map:
        obs = next((latest_by_type.get(k) for k in cat_keys if latest_by_type.get(k) is not None), None)
        if obs is None or obs.numeric_value is None:
            missing.append(model_key)
        else:
            mapped[model_key] = float(obs.numeric_value)
            source_ids.append(obs.id)

    # Urine Albumin & Urine Creatinine: check overrides (or derive if UACR exists ONLY when explicitly paired)
    if overrides and overrides.urine_albumin_ug_ml is not None:
        mapped["urine_albumin_ug_ml"] = float(overrides.urine_albumin_ug_ml)
    else:
        uacr_obs = latest_by_type.get("uacr")
        if uacr_obs is not None and uacr_obs.numeric_value is not None:
            # Preserve exact UACR ratio using reference urine_creatinine = 100 mg/dL when UACR is recorded
            mapped["urine_albumin_ug_ml"] = float(uacr_obs.numeric_value)
            mapped["urine_creatinine_mg_dl"] = 100.0
            source_ids.append(uacr_obs.id)
        else:
            missing.append("urine_albumin_ug_ml (or UACR observation)")

    if "urine_creatinine_mg_dl" not in mapped:
        if overrides and overrides.urine_creatinine_mg_dl is not None:
            mapped["urine_creatinine_mg_dl"] = float(overrides.urine_creatinine_mg_dl)
        else:
            missing.append("urine_creatinine_mg_dl")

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

    status_resp = get_research_model_status()
    eligible = len(missing) == 0 and status_resp.available
    notice = (
        "All 23 published-model features are mapped and ready for synthetic research inference."
        if len(missing) == 0
        else f"Missing required inputs for published model: {', '.join(missing)}."
    )

    return ResearchReadinessResponse(
        assessment_id=assessment.id,
        patient_id=patient.id,
        patient_code=patient.patient_code,
        is_synthetic_patient=patient.is_synthetic,
        eligible_for_research_inference=eligible,
        research_model_available=status_resp.available,
        missing_inputs=missing,
        mapped_inputs=mapped,
        source_observation_ids=sorted(set(source_ids)),
        notice=notice,
    )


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
            message="Published synthetic research inference service (port 8780) is unavailable.",
        )
    if readiness.missing_inputs:
        raise ApiError(
            status_code=422,
            code="RESEARCH_INPUTS_INCOMPLETE",
            message=f"Cannot run research prediction; missing inputs: {', '.join(readiness.missing_inputs)}",
        )

    assessment = get_assessment_or_404(session, assessment_id)
    base_url = settings.research_inference_url.rstrip("/")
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

    gb_prob = float(pred_raw["gradient_boosting_probability"])
    lr_prob = float(pred_raw["logistic_regression_probability"])
    if not (math.isfinite(gb_prob) and 0.0 <= gb_prob <= 1.0 and math.isfinite(lr_prob) and 0.0 <= lr_prob <= 1.0):
        raise ApiError(
            status_code=502,
            code="INVALID_RESEARCH_OUTPUT",
            message="Published inference returned invalid probability values.",
        )

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=staff_user.id,
            event_type="RESEARCH_PREDICTION_EXECUTED",
            entity_type="assessment",
            entity_id=assessment.id,
            outcome="SUCCESS",
            request_id=request_id,
            summary=(
                f"Synthetic research inference executed for {readiness.patient_code}: "
                f"GBDT={gb_prob:.4f}, LR={lr_prob:.4f}, bundle={str(pred_raw['model_bundle_sha256'])[:12]}."
            ),
        )
    )
    session.commit()

    return ResearchPredictionResultResponse(
        prediction_executed=True,
        assessment_id=assessment.id,
        patient_id=readiness.patient_id,
        patient_code=readiness.patient_code,
        target=str(pred_raw["target"]),
        horizon_months=int(pred_raw["horizon_months"]),
        model_family=str(pred_raw["model_family"]),
        model_bundle_identity=str(pred_raw["model_bundle_identity"]),
        model_bundle_sha256=str(pred_raw["model_bundle_sha256"]),
        gradient_boosting_probability=gb_prob,
        gradient_boosting_class=int(pred_raw["gradient_boosting_class"]),
        logistic_regression_probability=lr_prob,
        logistic_regression_class=int(pred_raw["logistic_regression_class"]),
        derived_features=dict(pred_raw["derived_features"]),
        source_observation_ids=readiness.source_observation_ids,
        assessment_cutoff_at=assessment.assessment_cutoff_at,
        predicted_at_utc=str(pred_raw["predicted_at_utc"]),
        limitations=(
            "SYNTHETIC RESEARCH INFERENCE ONLY · NOT JUDGE-APPROVED · "
            "NOT CLINICALLY VALIDATED · NOT INTENDED FOR DIAGNOSIS OR TREATMENT. "
            + str(pred_raw.get("limitations") or "")
        ),
    )
