"""Investigator agent: start an investigation, list them, and read one with its step-by-step trace."""
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.investigator import (
    ACTIONS,
    ROOT_CAUSES,
    InvestigatorUnavailable,
    ai_unavailable_reason,
    investigate_adset,
    investigations_last_24h,
)
from app.core.config import get_settings
from app.core.db import get_db, utcnow
from app.core.deps import CurrentUser, get_client_for_user, get_current_user, require_roles
from app.core.security import APPROVER_ROLES
from app.models import AdSet, Client, Investigation, Recommendation

router = APIRouter(tags=["investigations"])


def inv_out(inv: Investigation, client_name: str | None = None, adset_name: str | None = None,
            full: bool = False) -> dict:
    out = {
        "id": inv.id, "client_id": inv.client_id, "client": client_name, "adset_id": inv.adset_id,
        "adset": adset_name, "trigger": inv.trigger, "trigger_codes": inv.trigger_codes, "status": inv.status,
        "root_cause": inv.root_cause, "root_cause_label": ROOT_CAUSES.get(inv.root_cause or ""),
        "confidence": inv.confidence, "summary": inv.summary, "evidence": inv.evidence or [],
        "recommended_action": inv.recommended_action,
        "action_label": ACTIONS.get(inv.recommended_action or ""), "action_params": inv.action_params,
        "expected_impact": inv.expected_impact, "watch_next": inv.watch_next, "outcome": inv.outcome,
        "recommendation_id": inv.recommendation_id, "model": inv.model, "llm_calls": inv.llm_calls,
        "tool_calls": inv.tool_calls, "input_tokens": inv.input_tokens,
        "cached_input_tokens": inv.cached_input_tokens, "output_tokens": inv.output_tokens, "error": inv.error,
        "started_at": inv.started_at, "completed_at": inv.completed_at,
    }
    if full:
        out["steps"] = inv.steps or []
        out["codes"] = inv.codes or {}
    return out


@router.get("/investigations/status")
def investigator_status(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_settings()
    reason = ai_unavailable_reason()
    used = investigations_last_24h(db)
    if reason is None and used >= s.investigator_max_per_day:
        reason = f"Daily limit reached ({used} of {s.investigator_max_per_day} in the last 24 hours)."
    return {"available": reason is None, "reason": reason, "used_last_24h": used,
            "max_per_day": s.investigator_max_per_day, "auto": s.investigator_auto,
            "cooldown_hours": s.investigator_cooldown_hours}


@router.post("/clients/{client_id}/adsets/{adset_id}/investigate")
def start_investigation(client_id: uuid.UUID, adset_id: uuid.UUID,
                        user: CurrentUser = Depends(require_roles(*APPROVER_ROLES)), db: Session = Depends(get_db)):
    client = get_client_for_user(db, user, client_id)
    try:
        inv = investigate_adset(db, user.agency_id, client.id, adset_id, trigger="manual",
                                requested_by=user.user_id)
    except InvestigatorUnavailable as exc:
        raise HTTPException(exc.status_code, str(exc))
    adset = db.get(AdSet, inv.adset_id)
    return inv_out(inv, client.name, adset.name if adset else None, full=True)


@router.get("/investigations")
def list_investigations(client_id: uuid.UUID | None = None, adset_id: uuid.UUID | None = None,
                        limit: int = Query(50, le=200),
                        user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    q = (select(Investigation, Client.name, AdSet.name)
         .join(Client, Client.id == Investigation.client_id)
         .join(AdSet, AdSet.id == Investigation.adset_id)
         .where(Investigation.agency_id == user.agency_id)
         .order_by(Investigation.started_at.desc()).limit(limit))
    if client_id:
        q = q.where(Investigation.client_id == client_id)
    if adset_id:
        q = q.where(Investigation.adset_id == adset_id)
    return [inv_out(i, c, a) for i, c, a in db.execute(q).all()]


@router.get("/investigations/{investigation_id}")
def get_investigation(investigation_id: uuid.UUID, user: CurrentUser = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    row = db.execute(
        select(Investigation, Client.name, AdSet.name)
        .join(Client, Client.id == Investigation.client_id)
        .join(AdSet, AdSet.id == Investigation.adset_id)
        .where(Investigation.id == investigation_id, Investigation.agency_id == user.agency_id)).first()
    if row is None:
        raise HTTPException(404, "Investigation not found")
    return inv_out(*row, full=True)


def _rec_action(rec: Recommendation) -> str | None:
    if rec.action_type == "pause_adset":
        return "pause_adset"
    if rec.action_type == "update_budget":
        return "cut_budget" if ((rec.params or {}).get("change_percent") or 0) < 0 else "increase_budget"
    topic = (rec.params or {}).get("topic") if rec.action_type == "advice" else None
    return topic.split(":", 1)[0] if topic else None


def _same_action(rec: Recommendation, inv: Investigation) -> bool:
    action = _rec_action(rec)
    if action is None or action != inv.recommended_action:
        return False
    if action == "exclude_location":  # same region, not just any region
        wanted = ((inv.action_params or {}).get("location") or "").strip().lower()
        return wanted == ((rec.params or {}).get("location") or "").strip().lower()
    return True


def diagnoses_for(db: Session, agency_id: uuid.UUID, recs: list[Recommendation]) -> dict[uuid.UUID, dict]:
    """The AI diagnosis to show next to each suggestion: the linked one, else the latest for that ad set."""
    adset_ids = {r.adset_id for r in recs if r.adset_id}
    if not adset_ids:
        return {}
    invs = db.scalars(select(Investigation).where(
        Investigation.agency_id == agency_id, Investigation.adset_id.in_(adset_ids),
        Investigation.status == "completed", Investigation.started_at >= utcnow() - timedelta(hours=72))
        .order_by(Investigation.started_at.desc())).all()
    by_id = {i.id: i for i in invs}
    latest: dict[uuid.UUID, Investigation] = {}
    for i in invs:
        latest.setdefault(i.adset_id, i)
    out = {}
    for r in recs:
        inv = by_id.get(r.investigation_id) if r.investigation_id else None
        inv = inv or latest.get(r.adset_id)
        if inv is None:
            continue
        agrees = r.investigation_id == inv.id or _same_action(r, inv)
        out[r.id] = {"id": inv.id, "root_cause": inv.root_cause,
                     "root_cause_label": ROOT_CAUSES.get(inv.root_cause or ""), "confidence": inv.confidence,
                     "summary": inv.summary, "recommended_action": inv.recommended_action,
                     "action_label": ACTIONS.get(inv.recommended_action or ""), "agrees": agrees,
                     "proposed_by_ai": r.investigation_id == inv.id and r.agent_run_id == inv.agent_run_id}
    return out
