from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import AuditEvent
from app.schemas.persistence import AuditEventCreate


class AuditEventRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, payload: AuditEventCreate) -> AuditEvent:
        event = AuditEvent(
            actor_user_id=payload.actor_user_id,
            event_type=payload.event_type,
            entity_type=payload.entity_type,
            entity_id=payload.entity_id,
            outcome=payload.outcome,
            request_id=payload.request_id,
            summary=payload.summary,
        )
        self.session.add(event)
        self.session.flush()
        return event

    def list_recent(self, *, limit: int = 50) -> list[AuditEvent]:
        stmt = (
            select(AuditEvent)
            .order_by(AuditEvent.occurred_at.desc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    def count(self) -> int:
        stmt = select(func.count()).select_from(AuditEvent)
        return int(self.session.scalar(stmt) or 0)
