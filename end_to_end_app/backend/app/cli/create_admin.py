from datetime import datetime, timezone
import getpass
import sys

from sqlalchemy.orm import Session

from app.core.security import hash_password, validate_password_bounds
from app.database.session import get_session_factory, session_scope
from app.models.entities import User
from app.repositories.audit_repository import AuditEventRepository
from app.repositories.user_repository import UserRepository
from app.schemas.persistence import AuditEventCreate


def provision_admin(
    session: Session,
    *,
    email: str,
    display_name: str,
    password: str,
) -> User:
    normalized_email = email.strip().lower()
    if "@" not in normalized_email or "." not in normalized_email.split("@", 1)[-1]:
        raise ValueError("Enter a valid administrator email address.")

    cleaned_name = display_name.strip()
    if len(cleaned_name) < 2:
        raise ValueError("Display name must be at least 2 characters.")

    validate_password_bounds(password)

    user_repo = UserRepository(session)
    if user_repo.get_by_email(normalized_email) is not None:
        raise ValueError("An account with this email already exists.")

    now = datetime.now(timezone.utc)
    admin = User(
        email=normalized_email,
        display_name=cleaned_name,
        password_hash=hash_password(password),
        role="ADMIN",
        account_status="APPROVED",
        approved_at=now,
    )
    session.add(admin)
    session.flush()

    AuditEventRepository(session).create(
        AuditEventCreate(
            actor_user_id=admin.id,
            event_type="ADMIN_PROVISIONED",
            entity_type="user",
            entity_id=admin.id,
            outcome="SUCCESS",
            summary="Administrator account provisioned via CLI.",
        )
    )
    return admin


def main() -> int:
    print("Jatayuu - CKD Administrator Provisioning")
    display_name = input("Administrator display name: ").strip()
    email = input("Administrator email: ").strip()
    password = getpass.getpass("Administrator password (min 8 chars): ")
    confirm_password = getpass.getpass("Confirm administrator password: ")

    if password != confirm_password:
        print("Error: Passwords do not match.", file=sys.stderr)
        return 1

    try:
        with session_scope(get_session_factory()) as session:
            admin = provision_admin(
                session,
                email=email,
                display_name=display_name,
                password=password,
            )
            print(f"Administrator provisioned: {admin.email} (id={admin.id})")
            return 0
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
