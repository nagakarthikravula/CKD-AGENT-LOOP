from datetime import datetime
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.entities import Assessment, AssessmentReport, Patient


class ReportRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, report: AssessmentReport) -> AssessmentReport:
        self.session.add(report)
        self.session.flush()
        return report

    def get_by_id(self, report_id: str) -> Optional[AssessmentReport]:
        return self.session.get(AssessmentReport, report_id)

    def get_next_version(self, assessment_id: str) -> int:
        current_max = self.session.scalar(
            select(func.max(AssessmentReport.report_version)).where(
                AssessmentReport.assessment_id == assessment_id
            )
        )
        return int(current_max or 0) + 1

    def list_reports(
        self,
        *,
        search: Optional[str] = None,
        patient_id: Optional[str] = None,
        assessment_id: Optional[str] = None,
        status: Optional[str] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        archived: str = "exclude",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[tuple[AssessmentReport, Assessment, Patient]], int]:
        stmt = (
            select(AssessmentReport, Assessment, Patient)
            .join(Assessment, AssessmentReport.assessment_id == Assessment.id)
            .join(Patient, Assessment.patient_id == Patient.id)
        )
        count_stmt = (
            select(func.count())
            .select_from(AssessmentReport)
            .join(Assessment, AssessmentReport.assessment_id == Assessment.id)
            .join(Patient, Assessment.patient_id == Patient.id)
        )

        filters = []
        if search:
            term = f"%{search.strip().lower()}%"
            filters.append(
                or_(
                    func.lower(AssessmentReport.id).like(term),
                    func.lower(AssessmentReport.assessment_id).like(term),
                    func.lower(Patient.patient_code).like(term),
                )
            )
        if patient_id:
            filters.append(Assessment.patient_id == patient_id)
        if assessment_id:
            filters.append(AssessmentReport.assessment_id == assessment_id)
        if status:
            filters.append(AssessmentReport.lifecycle_status == status)
        if date_from:
            filters.append(AssessmentReport.created_at >= date_from)
        if date_to:
            filters.append(AssessmentReport.created_at <= date_to)
        if archived == "exclude":
            filters.append(AssessmentReport.archived_at.is_(None))
        elif archived == "only":
            filters.append(AssessmentReport.archived_at.is_not(None))

        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = int(self.session.scalar(count_stmt) or 0)
        rows = self.session.execute(
            stmt.order_by(AssessmentReport.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return [(r, a, p) for r, a, p in rows], total
