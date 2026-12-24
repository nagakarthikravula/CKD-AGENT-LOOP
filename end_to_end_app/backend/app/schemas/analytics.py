from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class DateCountPoint(BaseModel):
    date: str
    count: int


class PatientAnalyticsSummary(BaseModel):
    total: int
    active: int
    archived: int
    by_sex: dict[str, int]
    registrations_trend: list[DateCountPoint]


class ObservationAnalyticsSummary(BaseModel):
    total: int
    recorded_count: int
    missing_count: int
    patients_with_observations: int
    trend: list[DateCountPoint]


class AssessmentAnalyticsSummary(BaseModel):
    total: int
    draft: int
    validated: int
    submitted_awaiting_model: int
    completed_with_prediction: int = 0
    saved_without_prediction: int = 0
    cancelled: int
    trend: list[DateCountPoint]


class ReportAnalyticsSummary(BaseModel):
    total_report_versions: int
    distinct_assessments_reported: int
    trend: list[DateCountPoint]


class WorklistAnalyticsSummary(BaseModel):
    capacity: int
    occupied: int
    remaining: int
    utilization_percent: float
    status_counts: dict[str, int]


class OperationalAnalyticsResponse(BaseModel):
    range_label: str
    date_from: Optional[datetime]
    date_to: Optional[datetime]
    patients: PatientAnalyticsSummary
    observations: ObservationAnalyticsSummary
    assessments: AssessmentAnalyticsSummary
    reports: ReportAnalyticsSummary
    worklist: WorklistAnalyticsSummary
    model_analytics_available: bool = False
    prediction_executed: bool = False
    is_synthetic_only: bool = True
    notice: str
