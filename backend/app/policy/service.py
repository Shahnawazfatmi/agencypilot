"""Load and save versioned client policies."""
import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import ClientPolicy
from app.policy.schema import ClientPolicyModel


def get_active_policy(db: Session, agency_id: uuid.UUID, client_id: uuid.UUID) -> ClientPolicyModel:
    row = db.scalar(
        select(ClientPolicy)
        .where(
            ClientPolicy.agency_id == agency_id,
            ClientPolicy.client_id == client_id,
            ClientPolicy.is_active.is_(True),
        )
        .order_by(ClientPolicy.version.desc())
    )
    return ClientPolicyModel.model_validate(row.policy) if row else ClientPolicyModel()


def get_active_policy_row(db: Session, agency_id: uuid.UUID, client_id: uuid.UUID) -> ClientPolicy | None:
    return db.scalar(
        select(ClientPolicy)
        .where(
            ClientPolicy.agency_id == agency_id,
            ClientPolicy.client_id == client_id,
            ClientPolicy.is_active.is_(True),
        )
        .order_by(ClientPolicy.version.desc())
    )


def save_policy(
    db: Session,
    agency_id: uuid.UUID,
    client_id: uuid.UUID,
    policy: ClientPolicyModel,
    user_id: uuid.UUID | None = None,
) -> ClientPolicy:
    """Policies are versioned: the old version is kept (inactive) for audit."""
    current = get_active_policy_row(db, agency_id, client_id)
    version = (current.version + 1) if current else 1
    db.execute(
        update(ClientPolicy)
        .where(ClientPolicy.agency_id == agency_id, ClientPolicy.client_id == client_id)
        .values(is_active=False)
    )
    row = ClientPolicy(
        agency_id=agency_id,
        client_id=client_id,
        version=version,
        policy=policy.model_dump(mode="json"),
        is_active=True,
        created_by=user_id,
    )
    db.add(row)
    db.flush()
    return row
