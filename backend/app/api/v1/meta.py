"""Meta connection management. The access token is accepted once, encrypted, and never returned."""
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.sync import discover_ad_accounts, sync_account, sync_client
from app.core.audit import audit
from app.core.crypto import encrypt_str, key_version
from app.core.db import SessionLocal, get_db, utcnow
from app.core.deps import CurrentUser, get_client_for_user, get_current_user, require_roles
from app.core.security import ADMIN_ROLES, APPROVER_ROLES
from app.meta.base import MetaAuthError, MetaError
from app.meta.factory import client_for_token
from app.models import AdAccount, MetaConnection

router = APIRouter(prefix="/meta", tags=["meta"])

RECOMMENDED_PERMISSIONS = ["ads_read", "ads_management", "leads_retrieval", "pages_show_list",
                           "pages_read_engagement", "pages_manage_metadata"]


class ConnectionIn(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    access_token: str = Field(min_length=10)


class LinkIn(BaseModel):
    client_id: uuid.UUID | None  # null = unlink


class SyncIn(BaseModel):
    client_id: uuid.UUID | None = None
    wait: bool = False


def conn_out(c: MetaConnection) -> dict:
    return {"id": c.id, "label": c.label, "auth_type": c.auth_type, "meta_user_id": c.meta_user_id,
            "meta_user_name": c.meta_user_name, "scopes": c.scopes, "status": c.status,
            "missing_permissions": [p for p in RECOMMENDED_PERMISSIONS if p not in (c.scopes or [])],
            "last_checked_at": c.last_checked_at, "created_at": c.created_at}


def account_out(a: AdAccount) -> dict:
    return {"id": a.id, "meta_account_id": a.meta_account_id, "name": a.name, "currency": a.currency,
            "timezone": a.timezone, "account_status": a.account_status, "client_id": a.client_id,
            "connection_id": a.connection_id, "is_active": a.is_active, "last_synced_at": a.last_synced_at}


@router.post("/connections")
def create_connection(body: ConnectionIn, user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)),
                      db: Session = Depends(get_db)):
    """Store a Business Manager system-user token (validated against Meta first)."""
    meta = client_for_token(body.access_token)
    try:
        me = meta.get_me()
        scopes = meta.get_permissions()
    except MetaAuthError as exc:
        raise HTTPException(400, f"Meta rejected this token: {exc}")
    except MetaError as exc:
        raise HTTPException(502, f"Could not reach Meta: {exc}")
    conn = MetaConnection(
        agency_id=user.agency_id, label=body.label, meta_user_id=str(me["id"]), meta_user_name=me.get("name"),
        token_ciphertext=encrypt_str(body.access_token), key_version=key_version(), scopes=scopes,
        status="active", last_checked_at=utcnow(), created_by=user.user_id,
    )
    db.add(conn)
    db.flush()
    accounts = discover_ad_accounts(db, conn)
    audit(db, user.agency_id, "meta.connection_created", actor_type="user", actor_id=str(user.user_id),
          resource_type="meta_connection", resource_id=conn.id,
          details={"meta_user_id": conn.meta_user_id, "accounts_found": len(accounts)})
    db.commit()
    return {**conn_out(conn), "ad_accounts": [account_out(a) for a in accounts]}


@router.get("/connections")
def list_connections(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(MetaConnection).where(MetaConnection.agency_id == user.agency_id)).all()
    return [conn_out(c) for c in rows]


def _get_conn(db: Session, user: CurrentUser, conn_id: uuid.UUID) -> MetaConnection:
    conn = db.scalar(select(MetaConnection).where(MetaConnection.id == conn_id,
                                                  MetaConnection.agency_id == user.agency_id))
    if conn is None:
        raise HTTPException(404, "Connection not found")
    return conn


@router.post("/connections/{conn_id}/discover")
def discover(conn_id: uuid.UUID, user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)),
             db: Session = Depends(get_db)):
    conn = _get_conn(db, user, conn_id)
    try:
        accounts = discover_ad_accounts(db, conn)
    except MetaAuthError as exc:
        conn.status = "invalid"
        db.commit()
        raise HTTPException(400, f"Meta token is no longer valid: {exc}")
    db.commit()
    return [account_out(a) for a in accounts]


@router.delete("/connections/{conn_id}")
def revoke_connection(conn_id: uuid.UUID, user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)),
                      db: Session = Depends(get_db)):
    conn = _get_conn(db, user, conn_id)
    conn.status = "revoked"
    conn.token_ciphertext = b""  # destroy the credential
    audit(db, user.agency_id, "meta.connection_revoked", actor_type="user", actor_id=str(user.user_id),
          resource_type="meta_connection", resource_id=conn.id)
    db.commit()
    return conn_out(conn)


@router.get("/ad-accounts")
def list_ad_accounts(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(AdAccount).where(AdAccount.agency_id == user.agency_id)
                      .order_by(AdAccount.name)).all()
    return [account_out(a) for a in rows]


@router.post("/ad-accounts/{account_id}/link")
def link_account(account_id: uuid.UUID, body: LinkIn, user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)),
                 db: Session = Depends(get_db)):
    acct = db.scalar(select(AdAccount).where(AdAccount.id == account_id, AdAccount.agency_id == user.agency_id))
    if acct is None:
        raise HTTPException(404, "Ad account not found")
    if body.client_id is not None:
        get_client_for_user(db, user, body.client_id)  # must belong to the same agency
    old = acct.client_id
    acct.client_id = body.client_id
    audit(db, user.agency_id, "meta.account_linked", actor_type="user", actor_id=str(user.user_id),
          resource_type="ad_account", resource_id=acct.id,
          details={"meta_account_id": acct.meta_account_id, "from_client": str(old) if old else None,
                   "to_client": str(body.client_id) if body.client_id else None})
    db.commit()
    return account_out(acct)


def _sync_in_background(agency_id: uuid.UUID, client_id: uuid.UUID | None) -> None:
    with SessionLocal() as db:
        if client_id:
            sync_client(db, agency_id, client_id, trigger="manual")
        else:
            accounts = db.scalars(select(AdAccount).where(AdAccount.agency_id == agency_id,
                                                          AdAccount.client_id.is_not(None))).all()
            for a in accounts:
                sync_account(db, a, trigger="manual")


@router.post("/sync")
def sync(body: SyncIn, background: BackgroundTasks, user: CurrentUser = Depends(require_roles(*APPROVER_ROLES)),
         db: Session = Depends(get_db)):
    if body.client_id:
        get_client_for_user(db, user, body.client_id)
    if body.wait:
        if body.client_id:
            return {"results": sync_client(db, user.agency_id, body.client_id, trigger="manual")}
        accounts = db.scalars(select(AdAccount).where(AdAccount.agency_id == user.agency_id,
                                                      AdAccount.client_id.is_not(None))).all()
        return {"results": [sync_account(db, a, trigger="manual") for a in accounts]}
    background.add_task(_sync_in_background, user.agency_id, body.client_id)
    return {"status": "accepted"}

