import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_user, require_roles
from app.core.security import APPROVER_ROLES
from app.api.v1.investigations import diagnoses_for
from app.gateway.gateway import GatewayError, approve_and_execute, reject
from app.models import AdSet, Client, Recommendation

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


class RejectIn(BaseModel):
    note: str | None = None


def rec_out(r: Recommendation, client_name: str | None = None, adset_name: str | None = None,
            diagnosis: dict | None = None) -> dict:
    return {"id": r.id, "client_id": r.client_id, "client": client_name, "adset_id": r.adset_id,
            "adset": adset_name, "action_type": r.action_type, "title": r.title, "reason": r.reason,
            "params": r.params, "evidence": r.evidence, "finding_codes": r.finding_codes,
            "expected_daily_impact": r.expected_daily_impact, "priority": r.priority, "status": r.status,
            "policy_result": r.policy_result, "created_at": r.created_at, "expires_at": r.expires_at,
            "decided_at": r.decided_at, "investigation_id": r.investigation_id, "ai_diagnosis": diagnosis}


@router.get("")
def list_recommendations(client_id: uuid.UUID | None = None, status: str | None = Query(None),
                         limit: int = Query(100, le=500),
                         user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    q = (select(Recommendation, Client.name, AdSet.name)
         .join(Client, Client.id == Recommendation.client_id)
         .outerjoin(AdSet, AdSet.id == Recommendation.adset_id)
         .where(Recommendation.agency_id == user.agency_id)
         .order_by(Recommendation.created_at.desc(), Recommendation.priority.desc()).limit(limit))
    if client_id:
        q = q.where(Recommendation.client_id == client_id)
    if status:
        q = q.where(Recommendation.status.in_(status.split(",")))
    rows = db.execute(q).all()
    diagnoses = diagnoses_for(db, user.agency_id, [r for r, _, _ in rows])
    return [rec_out(r, c, a, diagnoses.get(r.id)) for r, c, a in rows]


@router.post("/{rec_id}/approve")
def approve(rec_id: uuid.UUID, user: CurrentUser = Depends(require_roles(*APPROVER_ROLES)),
            db: Session = Depends(get_db)):
    """Human approval -> Safety Gateway re-checks everything -> executes on Meta -> verifies."""
    try:
        return approve_and_execute(db, user.agency_id, rec_id, user.user_id)
    except GatewayError as exc:
        raise HTTPException(exc.status_code, str(exc))


@router.post("/{rec_id}/reject")
def reject_rec(rec_id: uuid.UUID, body: RejectIn, user: CurrentUser = Depends(require_roles(*APPROVER_ROLES)),
               db: Session = Depends(get_db)):
    try:
        return rec_out(reject(db, user.agency_id, rec_id, user.user_id, body.note))
    except GatewayError as exc:
        raise HTTPException(exc.status_code, str(exc))
