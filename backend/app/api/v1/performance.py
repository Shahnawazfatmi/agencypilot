import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.locations import assess_locations, lead_cities, location_metrics, merge_locations
from app.agents.metrics import compute_adset_metrics, evaluation_windows, totals
from app.agents.monitor import evaluate_adset
from app.core.db import get_db
from app.core.deps import CurrentUser, get_client_for_user, get_current_user
from app.models import Client, Lead, Recommendation
from app.policy.service import get_active_policy

router = APIRouter(tags=["performance"])


@router.get("/clients/{client_id}/performance")
def client_performance(client_id: uuid.UUID, days: int = Query(7, ge=1, le=90),
                       user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """Per ad set KPIs for the last N complete days, with the previous period and live findings."""
    client = get_client_for_user(db, user, client_id)
    policy = get_active_policy(db, user.agency_id, client.id)
    (cs, ce), (bs, be) = evaluation_windows(days)
    cur = compute_adset_metrics(db, user.agency_id, client.id, cs, ce)
    base = compute_adset_metrics(db, user.agency_id, client.id, bs, be)
    geo = location_metrics(db, user.agency_id, client.id, cs, ce)
    adsets = []
    flagged_in: dict[str, list[str]] = {}
    for adset_id, m in sorted(cur.items(), key=lambda kv: -kv[1].spend):
        findings = evaluate_adset(m, base.get(adset_id), policy, geo.get(adset_id))
        b = base.get(adset_id)
        assessed = assess_locations(geo.get(adset_id, []), m.leads, policy)
        for x in assessed.flagged:
            if m.is_active and not m.is_learning:
                flagged_in.setdefault(x.location, []).append(m.name)
        adsets.append({
            **m.to_dict(),
            "locations": [x.to_dict() for x in assessed.locations],
            "location_note": assessed.note,
            "baseline": {"spend": round(b.spend, 2), "leads": b.leads, "cpl": round(b.cpl, 2) if b.cpl else None,
                         "ctr": round(b.ctr, 4) if b.ctr else None} if b else None,
            "findings": [{"code": f.code, "severity": f.severity, "title": f.title, "detail": f.detail}
                         for f in findings],
        })
    return {
        "client": {"id": client.id, "name": client.name, "currency": client.currency},
        "window": {"start": cs, "end": ce}, "baseline_window": {"start": bs, "end": be},
        "targets": {"target_cpl": policy.performance.target_cpl, "max_cpl": policy.performance.max_cpl,
                    "target_qualified_cpl": policy.performance.target_qualified_cpl},
        "totals": totals(list(cur.values())), "baseline_totals": totals(list(base.values())),
        "adsets": adsets,
        "locations": [{**x.to_dict(), "flagged_in": flagged_in.get(x.location, [])}
                      for x in merge_locations(list(geo.values()))],
        "lead_cities": lead_cities(db, user.agency_id, client.id, cs, ce),
        "protected_locations": policy.locations.protected_locations,
    }


@router.get("/dashboard")
def dashboard(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """One row per client: last 7 days performance, pending approvals, leads waiting for review."""
    clients = db.scalars(select(Client).where(Client.agency_id == user.agency_id,
                                              Client.status == "active").order_by(Client.name)).all()
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=6)
    rows = []
    for c in clients:
        policy = get_active_policy(db, user.agency_id, c.id)
        t = totals(list(compute_adset_metrics(db, user.agency_id, c.id, start, end).values()))
        pending = db.scalar(select(func.count(Recommendation.id)).where(
            Recommendation.client_id == c.id, Recommendation.agency_id == user.agency_id,
            Recommendation.status == "pending")) or 0
        new_leads = db.scalar(select(func.count(Lead.id)).where(
            Lead.client_id == c.id, Lead.agency_id == user.agency_id, Lead.status == "new")) or 0
        rows.append({"client_id": c.id, "name": c.name, "last_7_days": t,
                     "target_cpl": policy.performance.target_cpl,
                     "cpl_status": None if t["cpl"] is None else
                     ("good" if t["cpl"] <= policy.performance.target_cpl else
                      "warning" if t["cpl"] <= policy.performance.max_cpl else "bad"),
                     "pending_approvals": int(pending), "leads_to_review": int(new_leads)})
    return {"window": {"start": start, "end": end}, "clients": rows}
