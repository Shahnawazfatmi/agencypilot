"""Lead list and sales-team status updates. PII is masked unless explicitly revealed (audited)."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.lead_quality import mask, mask_name, parse_field_data
from app.core.audit import audit
from app.core.crypto import decrypt_json
from app.core.db import get_db, utcnow
from app.core.deps import CurrentUser, get_client_for_user, get_current_user, require_roles
from app.core.security import PII_ROLES
from app.models import AdSet, Lead, LeadStatusEvent

router = APIRouter(tags=["leads"])

STATUSES = ("new", "contacted", "qualified", "junk", "converted", "lost")


class StatusIn(BaseModel):
    status: str = Field(pattern="^(new|contacted|qualified|junk|converted|lost)$")
    note: str | None = Field(None, max_length=2000)


def lead_out(lead: Lead, adset_name: str | None, reveal: bool) -> dict:
    fields = decrypt_json(lead.field_data_ciphertext) if lead.field_data_ciphertext else []
    p = parse_field_data(fields)
    out = {
        "id": lead.id, "client_id": lead.client_id, "status": lead.status, "adset": adset_name,
        "meta_lead_id": lead.meta_lead_id, "meta_ad_id": lead.meta_ad_id, "created_time": lead.created_time,
        "quality_flags": lead.quality_flags or [], "is_junk_suspected": lead.is_junk_suspected,
        "city": p.city,
        "name": p.name if reveal else mask_name(p.name),
        "phone": p.phone if reveal else mask(p.phone),
        "email": p.email if reveal else mask(p.email),
    }
    if reveal:
        out["answers"] = p.answers
    return out


@router.get("/clients/{client_id}/leads")
def list_leads(client_id: uuid.UUID, status: str | None = Query(None), limit: int = Query(100, le=500),
               user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    get_client_for_user(db, user, client_id)
    q = (select(Lead, AdSet.name).outerjoin(AdSet, AdSet.id == Lead.adset_id)
         .where(Lead.agency_id == user.agency_id, Lead.client_id == client_id)
         .order_by(Lead.created_time.desc()).limit(limit))
    if status:
        q = q.where(Lead.status == status)
    return [lead_out(lead, name, reveal=False) for lead, name in db.execute(q).all()]


def _get_lead(db: Session, user: CurrentUser, lead_id: uuid.UUID) -> Lead:
    lead = db.scalar(select(Lead).where(Lead.id == lead_id, Lead.agency_id == user.agency_id))
    if lead is None:
        raise HTTPException(404, "Lead not found")
    return lead


@router.get("/leads/{lead_id}")
def get_lead(lead_id: uuid.UUID, reveal: bool = False, user: CurrentUser = Depends(get_current_user),
             db: Session = Depends(get_db)):
    lead = _get_lead(db, user, lead_id)
    if reveal:
        if user.role not in PII_ROLES:
            raise HTTPException(403, "Your role cannot view lead contact details")
        audit(db, user.agency_id, "lead.pii_viewed", actor_type="user", actor_id=str(user.user_id),
              resource_type="lead", resource_id=lead.id)
        db.commit()
    adset = db.get(AdSet, lead.adset_id) if lead.adset_id else None
    history = db.scalars(select(LeadStatusEvent).where(LeadStatusEvent.lead_id == lead.id)
                         .order_by(LeadStatusEvent.created_at)).all()
    return {**lead_out(lead, adset.name if adset else None, reveal),
            "history": [{"from": h.from_status, "to": h.to_status, "note": h.note, "at": h.created_at}
                        for h in history]}


@router.patch("/leads/{lead_id}")
def update_lead_status(lead_id: uuid.UUID, body: StatusIn, user: CurrentUser = Depends(require_roles(*PII_ROLES)),
                       db: Session = Depends(get_db)):
    lead = _get_lead(db, user, lead_id)
    db.add(LeadStatusEvent(agency_id=user.agency_id, lead_id=lead.id, from_status=lead.status,
                           to_status=body.status, user_id=user.user_id, note=body.note))
    lead.status, lead.status_updated_at = body.status, utcnow()
    db.commit()
    return {"id": lead.id, "status": lead.status}
