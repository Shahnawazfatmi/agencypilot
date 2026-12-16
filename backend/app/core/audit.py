"""Append-only audit trail helper."""
import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog


def audit(
    db: Session,
    agency_id: uuid.UUID,
    event_type: str,
    *,
    actor_type: str = "system",
    actor_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | None = None,
    details: dict | None = None,
) -> AuditLog:
    entry = AuditLog(
        agency_id=agency_id,
        actor_type=actor_type,
        actor_id=str(actor_id) if actor_id else None,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else None,
        details=details or {},
    )
    db.add(entry)
    return entry
