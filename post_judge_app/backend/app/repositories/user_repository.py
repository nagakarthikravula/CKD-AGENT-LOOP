from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import User
from app.schemas.persistence import UserCreate


class UserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, payload: UserCreate) -> User:
        user = User(
            email=payload.email.strip().lower(),
            display_name=payload.display_name,
            password_hash=payload.password_hash,
            role=payload.role,
            account_status=payload.account_status,
        )
        self.session.add(user)
        self.session.flush()
        return user

    def get_by_id(self, user_id: str) -> Optional[User]:
        return self.session.get(User, user_id)

    def get_by_email(self, email: str) -> Optional[User]:
        stmt = select(User).where(User.email == email.strip().lower())
        return self.session.scalar(stmt)

    def list_all(self, *, limit: int = 100, offset: int = 0) -> list[User]:
        stmt = select(User).order_by(User.created_at.asc()).limit(limit).offset(offset)
        return list(self.session.scalars(stmt).all())
