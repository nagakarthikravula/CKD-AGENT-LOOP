from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Literal, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clinical_catalog import CLINICAL_PARAMETERS, REGISTRATION_REQUIRED_PARAMETERS
from app.models.entities import ClinicalObservation, Patient
from app.schemas.clinical import (
    AssessmentPreparationResponse,
    HistoricalAvailabilitySummary,
    PatientMedicalHistorySummary,
    PreparedParameterMeasurement,
    RecordQualityIssue,
    RecordQualitySummary,
)
from app.services.patient_service import get_patient_or_404, to_patient_response

RecordQualityCategory = Literal[
    "RECORDS_AVAILABLE",
    "RECORDS_REQUIRE_REVIEW",
    "NO_CLINICAL_RECORDS",
    "CLINICAL_INFORMATION_INCOMPLETE",
]


def _to_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _is_value_within_bounds(
    value: Optional[float], min_val: float, max_val: float, inclusive: bool
) -> bool:
    if value is None:
        return False
    if inclusive:
        return min_val <= value <= max_val
    return min_val < value < max_val


def compute_source_digest(
    patient_id: str,
    cutoff_utc: datetime,
    selected_observations: list[ClinicalObservation],
) -> str:
    payload = {
        "patient_id": patient_id,
        "cutoff_at": cutoff_utc.isoformat(),
        "observations": [
            {
                "id": obs.id,
                "observation_type": obs.observation_type,
                "observed_at": _to_utc(obs.observed_at).isoformat(),
                "numeric_value": obs.numeric_value,
                "is_missing": obs.is_missing,
                "unit": obs.unit,
            }
            for obs in sorted(selected_observations, key=lambda o: (o.observation_type, o.id))
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def prepare_patient_assessment(
    session: Session,
    *,
    patient_id: str,
    cutoff_at: Optional[datetime] = None,
) -> AssessmentPreparationResponse:
    patient: Patient = get_patient_or_404(session, patient_id)
    patient_resp = to_patient_response(session, patient)
    cutoff_utc = _to_utc(cutoff_at) if cutoff_at is not None else datetime.now(timezone.utc)

    total_all_time = session.scalar(
        select(func.count(ClinicalObservation.id)).where(
            ClinicalObservation.patient_id == patient_id
        )
    ) or 0

    obs_as_of = list(
        session.scalars(
            select(ClinicalObservation)
            .where(
                ClinicalObservation.patient_id == patient_id,
                ClinicalObservation.observed_at <= cutoff_utc,
            )
            .order_by(
                ClinicalObservation.observed_at.desc(),
                ClinicalObservation.created_at.desc(),
                ClinicalObservation.id.desc(),
            )
        ).all()
    )

    by_type: dict[str, list[ClinicalObservation]] = {}
    for obs in obs_as_of:
        by_type.setdefault(obs.observation_type, []).append(obs)

    latest_measurements: list[PreparedParameterMeasurement] = []
    selected_observations: list[ClinicalObservation] = []
    issues: list[RecordQualityIssue] = []
    parameter_counts: dict[str, int] = {}

    if patient.archived_at is not None:
        issues.append(
            RecordQualityIssue(
                code="ARCHIVED_PATIENT",
                severity="warning",
                observation_type=None,
                message="This patient record is archived. Restore the patient record before creating or submitting a new assessment.",
            )
        )

    if patient.synthetic_age_years is None or not patient.synthetic_sex:
        issues.append(
            RecordQualityIssue(
                code="PATIENT_DETAILS_INCOMPLETE",
                severity="warning",
                observation_type=None,
                message="Patient age or sex is missing from Patient Details.",
            )
        )

    for param_key, meta in CLINICAL_PARAMETERS.items():
        type_rows = by_type.get(param_key, [])
        count = len(type_rows)
        parameter_counts[param_key] = count

        if count == 0:
            latest_measurements.append(
                PreparedParameterMeasurement(
                    observation_type=param_key,
                    label=meta.label,
                    category=meta.category,
                    canonical_unit=meta.canonical_unit,
                    observation_id=None,
                    numeric_value=None,
                    is_missing=True,
                    original_value=None,
                    original_unit=None,
                    observed_at=None,
                    record_count_as_of_cutoff=0,
                    has_same_timestamp_conflict=False,
                    out_of_range=False,
                    is_required_for_registration=param_key in REGISTRATION_REQUIRED_PARAMETERS,
                )
            )
            if param_key in REGISTRATION_REQUIRED_PARAMETERS and len(obs_as_of) > 0:
                issues.append(
                    RecordQualityIssue(
                        code="MISSING_CORE_PARAMETER",
                        severity="warning",
                        observation_type=param_key,
                        message=f"{meta.label} has no recorded measurement on or before the assessment cutoff.",
                    )
                )
            continue

        latest = type_rows[0]
        selected_observations.append(latest)
        latest_ts = _to_utc(latest.observed_at)

        same_ts_rows = [
            row for row in type_rows if _to_utc(row.observed_at) == latest_ts
        ]
        distinct_vals = {
            (row.is_missing, row.numeric_value) for row in same_ts_rows
        }
        has_conflict = len(same_ts_rows) > 1 and len(distinct_vals) > 1
        if has_conflict:
            issues.append(
                RecordQualityIssue(
                    code="SAME_TIMESTAMP_CONFLICT",
                    severity="warning",
                    observation_type=param_key,
                    message=(
                        f"{meta.label} has {len(same_ts_rows)} conflicting records sharing "
                        f"the exact timestamp {latest_ts.isoformat()}. Using most recently recorded entry."
                    ),
                )
            )

        out_of_range = False
        if latest.is_missing:
            issues.append(
                RecordQualityIssue(
                    code="MISSING_FLAGGED_MEASUREMENT",
                    severity="warning",
                    observation_type=param_key,
                    message=f"Latest {meta.label} entry is marked as not recorded.",
                )
            )
        else:
            in_bounds = _is_value_within_bounds(
                latest.numeric_value,
                float(meta.min_value),
                float(meta.max_value),
                bool(meta.bounds_inclusive),
            )
            if not in_bounds:
                out_of_range = True
                issues.append(
                    RecordQualityIssue(
                        code="OUT_OF_RANGE_MEASUREMENT",
                        severity="warning",
                        observation_type=param_key,
                        message=(
                            f"Latest {meta.label} ({latest.numeric_value} {meta.canonical_unit}) "
                            f"is outside the expected range ({meta.min_value}–{meta.max_value} {meta.canonical_unit})."
                        ),
                    )
                )

        latest_measurements.append(
            PreparedParameterMeasurement(
                observation_type=param_key,
                label=meta.label,
                category=meta.category,
                canonical_unit=meta.canonical_unit,
                observation_id=latest.id,
                numeric_value=latest.numeric_value,
                is_missing=latest.is_missing,
                original_value=latest.original_value,
                original_unit=latest.original_unit,
                observed_at=latest_ts,
                record_count_as_of_cutoff=count,
                has_same_timestamp_conflict=has_conflict,
                out_of_range=out_of_range,
                is_required_for_registration=param_key in REGISTRATION_REQUIRED_PARAMETERS,
            )
        )

    observed_dates = [_to_utc(obs.observed_at) for obs in obs_as_of]
    params_with_records = sum(1 for c in parameter_counts.values() if c > 0)
    params_with_repeated = sum(1 for c in parameter_counts.values() if c >= 2)

    if len(obs_as_of) > 0 and params_with_repeated == 0:
        issues.append(
            RecordQualityIssue(
                code="SINGLE_MEASUREMENT_ONLY",
                severity="info",
                observation_type=None,
                message="Only single-point measurements exist as of the cutoff; longitudinal comparison requires repeated observations.",
            )
        )

    historical_summary = HistoricalAvailabilitySummary(
        total_observations_as_of_cutoff=len(obs_as_of),
        total_observations_all_time=int(total_all_time),
        excluded_future_observations=max(0, int(total_all_time) - len(obs_as_of)),
        earliest_observed_at=min(observed_dates) if observed_dates else None,
        latest_observed_at=max(observed_dates) if observed_dates else None,
        parameters_with_records=params_with_records,
        parameters_with_repeated_measurements=params_with_repeated,
        has_longitudinal_records=params_with_repeated > 0,
        parameter_counts=parameter_counts,
    )

    missing_required_core = any(
        m.is_required_for_registration and (m.observation_id is None or m.is_missing)
        for m in latest_measurements
    )

    if len(obs_as_of) == 0:
        category: RecordQualityCategory = "NO_CLINICAL_RECORDS"
        summary_message = (
            "No clinical observations are recorded for this patient on or before the selected cutoff."
        )
    elif (
        patient.registration_status != "COMPLETE"
        or patient.synthetic_age_years is None
        or not patient.synthetic_sex
        or missing_required_core
    ):
        category = "CLINICAL_INFORMATION_INCOMPLETE"
        summary_message = (
            "Core patient details or baseline clinical measurements are incomplete as of the selected cutoff."
        )
    elif any(issue.severity == "warning" for issue in issues):
        category = "RECORDS_REQUIRE_REVIEW"
        summary_message = (
            "Clinical records were retrieved, but one or more items require clinical review before finalizing."
        )
    else:
        category = "RECORDS_AVAILABLE"
        summary_message = (
            "Patient details and baseline clinical measurements are available and ready for assessment."
        )

    record_quality = RecordQualitySummary(
        category=category,
        summary_message=summary_message,
        model_eligibility_status="UNDETERMINED_AWAITING_CONTRACT",
        model_eligibility_notice=(
            "Model input eligibility remains provisional until the approved upstream model contract is released."
        ),
        issues=issues,
    )

    medical_history = PatientMedicalHistorySummary(
        diabetes_status=patient.diabetes_history,  # type: ignore[arg-type]
        hypertension_status=patient.hypertension_history,  # type: ignore[arg-type]
        smoking_status="UNKNOWN",
        cvd_history_status="UNKNOWN",
        ckd_history_status="UNKNOWN",
        prior_aki_status="UNKNOWN",
        family_history_kidney_disease="UNKNOWN",
    )

    prepared_ids = sorted(obs.id for obs in selected_observations)
    digest = compute_source_digest(patient.id, cutoff_utc, selected_observations)

    from app.services.research_inference_service import evaluate_patient_research_readiness

    rr = evaluate_patient_research_readiness(
        session,
        patient=patient,
        cutoff_utc=cutoff_utc,
        assessment_id="preparation",
    )

    return AssessmentPreparationResponse(
        patient=patient_resp,
        medical_history=medical_history,
        cutoff_at=cutoff_utc,
        is_archived_patient=patient.archived_at is not None,
        latest_measurements=latest_measurements,
        historical_summary=historical_summary,
        record_quality=record_quality,
        prepared_observation_ids=prepared_ids,
        source_digest=digest,
        research_eligible=rr.eligible_for_research_inference,
        research_missing_inputs=rr.missing_inputs,
        research_model_available=rr.research_model_available,
    )
