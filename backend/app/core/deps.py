"""FastAPI dependencies: current user, tenant scoping, role checks."""
import uuid
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import decode_access_token
from app.models import AgencyMember, Client, User

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    user_id: uuid.UUID
    agency_id: uuid.UUID
    role: str
    email: str


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> CurrentUser:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = decode_access_token(creds.credentials)
        user_id = uuid.UUID(payload["sub"])
        agency_id = uuid.UUID(payload["agency"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")

    # Re-check membership on every request so removed users / changed roles apply immediately.
    row = db.execute(
        select(AgencyMember.role, User.email, User.is_active)
        .join(User, User.id == AgencyMember.user_id)
        .where(AgencyMember.user_id == user_id, AgencyMember.agency_id == agency_id)
    ).first()
    if row is None or not row.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User is not an active member of this agency")
    return CurrentUser(user_id=user_id, agency_id=agency_id, role=row.role, email=row.email)


def require_roles(*roles: str):
    def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Requires role: {', '.join(roles)}")
        return user

    return checker


def get_client_for_user(db: Session, user: CurrentUser, client_id: uuid.UUID) -> Client:
    """Tenant-scoped lookup: a client from another agency is indistinguishable from a missing one."""
    client = db.scalar(select(Client).where(Client.id == client_id, Client.agency_id == user.agency_id))
    if client is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Client not found")
    return client
