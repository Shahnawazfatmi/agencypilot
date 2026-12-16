"""Run the agents on demand and inspect their history, reports, executions and audit log."""
import uuid
from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.pipeline import run_client_cycle
from app.agents.reporting import generate_daily_report
from app.core.db import get_db
from app.core.deps import CurrentUser, get_client_for_user, get_current_user, require_roles
from app.core.security import ADMIN_ROLES, APPROVER_ROLES
from app.models import AgentRun, AuditLog, Execution, Report

router = APIRouter(tags=["agents"])


class RunIn(BaseModel):
    sync: bool = True
    report: bool = False
    investigate: bool = False  # also let the Investigator agent look into new problems (AI calls)


@router.post("/agents/run/{client_id}")
def run_agents(client_id: uuid.UUID, body: RunIn, user: CurrentUser = Depends(require_roles(*APPROVER_ROLES)),
               db: Session = Depends(get_db)):
    get_client_for_user(db, user, client_id)
    return run_client_cycle(db, user.agency_id, client_id, sync=body.sync, report=body.report,
                            investigate=body.investigate, trigger="manual")


@router.get("/agents/runs")
def list_runs(client_id: uuid.UUID | None = None, limit: int = Query(50, le=200),
              user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(AgentRun).where(AgentRun.agency_id == user.agency_id).order_by(AgentRun.started_at.desc()).limit(limit)
    if client_id:
        q = q.where(AgentRun.client_id == client_id)
    return [{"id": r.id, "client_id": r.client_id, "agent": r.agent, "trigger": r.trigger, "status": r.status,
             "summary": r.summary, "error": r.error, "started_at": r.started_at, "completed_at": r.completed_at}
            for r in db.scalars(q).all()]


@router.post("/clients/{client_id}/reports/daily")
def create_daily_report(client_id: uuid.UUID, report_date: date | None = None,
                        user: CurrentUser = Depends(require_roles(*APPROVER_ROLES)), db: Session = Depends(get_db)):
    get_client_for_user(db, user, client_id)
    r = generate_daily_report(db, user.agency_id, client_id, report_date=report_date, notify=False, trigger="manual")
    return {"id": r.id, "report_date": r.report_date, "generated_by": r.generated_by, "text": r.text,
            "facts": r.facts}


@router.get("/clients/{client_id}/reports")
def list_reports(client_id: uuid.UUID, limit: int = Query(10, le=100),
                 user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    get_client_for_user(db, user, client_id)
    rows = db.scalars(select(Report).where(Report.agency_id == user.agency_id, Report.client_id == client_id)
                      .order_by(Report.created_at.desc()).limit(limit)).all()
    return [{"id": r.id, "report_date": r.report_date, "generated_by": r.generated_by, "text": r.text,
             "created_at": r.created_at} for r in rows]


@router.get("/executions")
def list_executions(client_id: uuid.UUID | None = None, limit: int = Query(100, le=500),
                    user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    q = select(Execution).where(Execution.agency_id == user.agency_id).order_by(Execution.executed_at.desc()).limit(limit)
    if client_id:
        q = q.where(Execution.client_id == client_id)
    return [{"id": e.id, "client_id": e.client_id, "recommendation_id": e.recommendation_id,
             "action_type": e.action_type, "request": e.request, "before": e.before_state, "after": e.after_state,
             "status": e.status, "reconciled": e.reconciled, "error": e.error, "executed_at": e.executed_at}
            for e in db.scalars(q).all()]


@router.get("/audit")
def list_audit(limit: int = Query(200, le=1000), user: CurrentUser = Depends(require_roles(*ADMIN_ROLES)),
               db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).where(AuditLog.agency_id == user.agency_id)
                      .order_by(AuditLog.created_at.desc()).limit(limit)).all()
    return [{"id": a.id, "actor_type": a.actor_type, "actor_id": a.actor_id, "event_type": a.event_type,
             "resource_type": a.resource_type, "resource_id": a.resource_id, "details": a.details,
             "created_at": a.created_at} for a in rows]
