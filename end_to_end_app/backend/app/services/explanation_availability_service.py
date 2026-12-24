from sqlalchemy.orm import Session

from app.schemas.reports import ExplanationAvailabilityResponse
from app.services.assessment_service import get_assessment_or_404


def get_explanation_availability(
    session: Session,
    assessment_id: str,
) -> ExplanationAvailabilityResponse:
    """Fail-closed explanation availability check.

    Never exposes unexpected unapproved Prediction or Explanation rows while
    model activation remains unauthorized.
    """
    assessment = get_assessment_or_404(session, assessment_id)

    if assessment.assessment_status != "SUBMITTED_AWAITING_MODEL":
        return ExplanationAvailabilityResponse(
            assessment_id=assessment.id,
            assessment_status=assessment.assessment_status,
            prediction_executed=False,
            explanation_available=False,
            model_available=False,
            reason_code="ASSESSMENT_NOT_SUBMITTED",
            message=(
                "Model explanations are unavailable because this assessment has not "
                "been submitted and no approved model is active."
            ),
        )

    return ExplanationAvailabilityResponse(
        assessment_id=assessment.id,
        assessment_status=assessment.assessment_status,
        prediction_executed=False,
        explanation_available=False,
        model_available=False,
        reason_code="MODEL_UNAVAILABLE",
        message=(
            "Model explanation unavailable because no authorized prediction has been "
            "executed. No approved model is currently available."
        ),
    )
