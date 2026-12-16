import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.db import get_db
from app.core.deps import CurrentUser, get_client_for_user, get_current_user, require_roles
from app.core.security import ADMIN_ROLES
from app.models import AdAccount, Client
from app.policy.schema import ClientPolicyModel
from app.policy.service import get_active_policy_row, save_policy

router = APIRouter(prefix="/clients", tags=["clients"])


class ClientIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    industry: str | None = None
    timezone: str = "Asia/Kolkata"
    currency: str = Field("INR", min_length=3, max_length=3)


class ClientPatch(BaseModel):
    name: str | None = None
    industry: str | None = None
    status: str | None = Field(None, pattern="^(active|archived)$")


def client_out(c: Client, accounts: list[AdAccount] | None = None) -> dict:
    out = {"id": c.id, "name": c.name, "industry": c.industry, "timezone": c.timezone,
           "currency": c.currency, "status": c.status, "created_at": c.created_at}
    if accounts is not None:
        out["ad_accounts"] = [{"id": a.id, "meta_account_id": a.meta_account_id, "name": a.name,
                               "last_synced_at": a.last_synced_at} for a in accounts]
    return out


@router.get("")
def list_clients(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    clients = db.scalars(select(Client).where(Client.agency_id == user.agency_id).order_by(Client.name)).all()
    accounts = db.scalars(select(AdAccount).where(AdAccount.agency_id == user.agency_id)).all()
    by_client: dict[uuid.UUID, list] = {}
    for a in accounts:
        if a.client_id:
            by_client.setdefault(a.client_id, []).append(a)
    return [client_out(c, by_client.get(c.id, [])) for c in clients]


@router.post("")
def create_client(body: ClientIn, user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)),
                  db: Session = Depends(get_db)):
    c = Client(agency_id=user.agency_id, **body.model_dump())
    db.add(c)
    db.flush()
    save_policy(db, user.agency_id, c.id, ClientPolicyModel(currency=c.currency), user.user_id)
    audit(db, user.agency_id, "client.created", actor_type="user", actor_id=str(user.user_id),
          resource_type="client", resource_id=c.id, details={"name": c.name})
    db.commit()
    return client_out(c, [])


@router.get("/{client_id}")
def get_client(client_id: uuid.UUID, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    c = get_client_for_user(db, user, client_id)
    accounts = db.scalars(select(AdAccount).where(AdAccount.agency_id == user.agency_id,
                                                  AdAccount.client_id == c.id)).all()
    policy = get_active_policy_row(db, user.agency_id, c.id)
    return {**client_out(c, list(accounts)), "policy_version": policy.version if policy else None}


@router.patch("/{client_id}")
def update_client(client_id: uuid.UUID, body: ClientPatch, user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)),
                  db: Session = Depends(get_db)):
    c = get_client_for_user(db, user, client_id)
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(c, k, v)
    audit(db, user.agency_id, "client.updated", actor_type="user", actor_id=str(user.user_id),
          resource_type="client", resource_id=c.id, details=changes)
    db.commit()
    return client_out(c)
