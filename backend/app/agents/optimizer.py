"""Agent 5 - Optimization Agent (rules; AI only writes the narrative in reports).

Turns monitor findings into ranked, evidence-backed recommendations. It never touches
Meta: a human approves, then the Safety Gateway re-checks everything and executes.
Replaces: deciding by hand what to pause, cut or scale every day.
"""
import hashlib
import math
import uuid
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.locations import location_metrics
from app.agents.metrics import AdSetMetrics, compute_adset_metrics, evaluation_windows
from app.agents.monitor import Finding, evaluate_adset
from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import utcnow
from app.models import AdAccount, AdSet, AgentRun, Execution, Recommendation
from app.policy.schema import ClientPolicyModel, to_major, to_minor
from app.policy.service import get_active_policy

EXECUTABLE = {"pause_adset", "resume_adset", "update_budget"}
SEVERE = {"spend_no_leads", "high_junk_rate"}
NEEDS_CUT = {"cpl_above_max", "cpl_spike", "poor_lead_quality"}


def snapshot_of(adset: AdSet) -> dict:
    return {
        "status": adset.status,
        "effective_status": adset.effective_status,
        "daily_budget": adset.daily_budget,
        "learning_status": adset.learning_status,
    }


def _round_down(minor: float) -> int:
    return int(math.floor(minor / 100.0)) * 100


def _round_up(minor: float) -> int:
    return int(math.ceil(minor / 100.0)) * 100


def _active_budget_total(db: Session, agency_id: uuid.UUID, client_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(AdSet.daily_budget), 0))
            .join(AdAccount, AdAccount.id == AdSet.ad_account_id)
            .where(
                AdAccount.agency_id == agency_id,
                AdAccount.client_id == client_id,
                AdSet.effective_status == "ACTIVE",
            )
        )
        or 0
    )


def actions_used_today(db: Session, agency_id: uuid.UUID, client_id: uuid.UUID) -> int:
    """Executed + still-pending actionable recommendations created in the last 24h."""
    since = utcnow() - timedelta(hours=24)
    executed = db.scalar(
        select(func.count(Execution.id)).where(
            Execution.agency_id == agency_id, Execution.client_id == client_id,
            Execution.executed_at >= since, Execution.status == "succeeded",
        )
    ) or 0
    pending = db.scalar(
        select(func.count(Recommendation.id)).where(
            Recommendation.agency_id == agency_id, Recommendation.client_id == client_id,
            Recommendation.status == "pending", Recommendation.action_type.in_(EXECUTABLE),
        )
    ) or 0
    return int(executed) + int(pending)


def _proposals_for(m: AdSetMetrics, adset: AdSet, findings: list[Finding], policy: ClientPolicyModel,
                   headroom_minor: int | None) -> list[dict]:
    codes = {f.code for f in findings}
    if not codes or codes & {"learning", "insufficient_data"}:
        return []
    s, b, p = policy.safety, policy.budget, policy.performance
    prefix = f"{m.name}: "
    short = [f.title[len(prefix):] if f.title.startswith(prefix) else f.title for f in findings]
    reasons = " ".join(f.detail for f in findings if f.code not in {"efficient", "junk_watch"})
    titles = "; ".join(t[:1].upper() + t[1:] for t in short)
    evidence = {"findings": [{"code": f.code, "title": f.title, "detail": f.detail} for f in findings],
                "metrics": findings[0].evidence}
    out: list[dict] = []
    budget = adset.daily_budget
    cpl = m.cpl

    severe = bool(codes & SEVERE) or ("cpl_above_max" in codes and cpl is not None
                                      and cpl >= p.max_cpl * p.pause_when_cpl_above_max_percent / 100)
    cut_codes = codes & NEEDS_CUT
    if "creative_fatigue" in codes and not severe and cut_codes <= {"cpl_spike"}:
        cut_codes = set()  # fatigue explains the CPL rise: refresh the creative instead of cutting budget
    wants_cut = severe or bool(cut_codes)

    if severe and s.allow_adset_pause:
        out.append({
            "action_type": "pause_adset", "params": {"status": "PAUSED"},
            "title": f"Pause '{m.name}'",
            "reason": f"{titles}. {reasons}".strip(),
            "impact": m.avg_daily_spend, "priority": m.avg_daily_spend,
            "codes": sorted(codes), "evidence": evidence,
        })
    elif wants_cut and s.allow_budget_changes and budget:
        new = max(_round_up(budget * (1 - b.max_decrease_percent / 100)), to_minor(b.min_daily_budget))
        if new < budget:
            saved = to_major(budget - new)
            out.append({
                "action_type": "update_budget",
                "params": {"daily_budget": new, "from_daily_budget": budget,
                           "change_percent": round((new - budget) / budget * 100, 1)},
                "title": f"Cut '{m.name}' budget Rs {to_major(budget):,.0f} -> Rs {to_major(new):,.0f}",
                "reason": f"{titles}. {reasons}".strip(),
                "impact": saved, "priority": saved * 0.8,
                "codes": sorted(codes), "evidence": evidence,
            })
    elif wants_cut and not budget:
        out.append(_advice(m, codes, evidence, "Budget is set at campaign level (CBO) or lifetime budget - "
                           "adjust it manually in Ads Manager. " + reasons, topic="manual_budget"))

    if "efficient" in codes and s.allow_budget_changes:
        if not budget:
            out.append(_advice(m, codes, evidence, "Efficient, but budget is at campaign level - consider "
                               "raising the campaign budget manually.", topic="manual_budget"))
        else:
            new = _round_down(budget * (1 + b.max_increase_percent / 100))
            delta = new - budget
            if delta > 0 and (headroom_minor is None or delta <= headroom_minor):
                extra_leads = to_major(delta) / cpl if cpl else None
                out.append({
                    "action_type": "update_budget",
                    "params": {"daily_budget": new, "from_daily_budget": budget,
                               "change_percent": round(delta / budget * 100, 1),
                               "expected_extra_leads_per_day": round(extra_leads, 2) if extra_leads else None},
                    "title": f"Increase '{m.name}' budget Rs {to_major(budget):,.0f} -> Rs {to_major(new):,.0f}",
                    "reason": f"{titles}. Out of learning phase and stable versus the previous period.",
                    "impact": to_major(delta),
                    "priority": to_major(delta) * (p.target_cpl / cpl if cpl else 1) * 0.7,
                    "codes": sorted(codes), "evidence": evidence,
                })
            elif delta > 0:
                out.append(_advice(m, codes, evidence, "Efficient, but the client's daily spend limit has no "
                                   "headroom. Raise the limit or move budget from a weaker ad set.",
                                   topic="no_headroom"))

    if "creative_fatigue" in codes:
        f = next(x for x in findings if x.code == "creative_fatigue")
        out.append(_advice(m, codes, evidence, f.detail, title=f"Refresh the creative in '{m.name}'",
                           topic="refresh_creative"))
    if "suspected_junk" in codes:
        f = next(x for x in findings if x.code == "suspected_junk")
        out.append(_advice(m, codes, evidence, f.detail, title=f"Review leads from '{m.name}'", topic="review_leads"))
    for f in findings:
        if f.code != "location_underperforming":
            continue
        loc = f.evidence["location"]
        waste_per_day = f.evidence["wasted_spend"] / max(m.days_with_data, 1)
        out.append(_advice(
            m, codes, {**evidence, "metrics": f.evidence}, f"{f.detail} AgencyPilot can't change targeting yet: "
            "remove this region in Ads Manager, or move it to its own ad set with a smaller budget.",
            title=exclude_location_title(loc, m.name), topic=location_topic(loc),
            params={"location": loc, "dimension": "region"}, impact=round(waste_per_day, 2)))
    return out


def location_topic(location: str) -> str:
    return f"exclude_location:{location.strip().lower()}"


def exclude_location_title(location: str, adset_name: str) -> str:
    return f"Exclude {location} from '{adset_name}'"


def _advice(m: AdSetMetrics, codes: set[str], evidence: dict, reason: str, title: str | None = None, *,
            topic: str = "check", params: dict | None = None, impact: float | None = None) -> dict:
    """A suggestion for a person (no Meta change). `topic` tells suggestions on one ad set apart."""
    return {"action_type": "advice", "params": {"topic": topic, **(params or {})},
            "title": title or f"Check '{m.name}'", "reason": reason,
            "impact": impact, "priority": 0.0, "codes": sorted(codes), "evidence": evidence}


def advice_key(client_id, adset_id, topic: str, window_end: date) -> str:
    digest = hashlib.sha256(topic.encode()).hexdigest()[:12]
    return f"{client_id}:{adset_id}:advice:{digest}:{window_end.isoformat()}"


def open_advice(db: Session, adset_id: uuid.UUID, topic: str, title: str | None = None) -> Recommendation | None:
    """A suggestion on the same subject that is still waiting (matched by topic, or by title for older rows)."""
    for r in db.scalars(select(Recommendation).where(
            Recommendation.adset_id == adset_id, Recommendation.status.in_(("pending", "info")),
            Recommendation.action_type == "advice").order_by(Recommendation.created_at.desc())).all():
        if (r.params or {}).get("topic") == topic or (title is not None and r.title == title):
            return r
    return None


def run_monitor_and_optimize(
    db: Session, agency_id: uuid.UUID, client_id: uuid.UUID, *, trigger: str = "schedule",
    today: date | None = None,
) -> dict:
    policy = get_active_policy(db, agency_id, client_id)
    run = AgentRun(agency_id=agency_id, client_id=client_id, agent="monitor_optimize", trigger=trigger)
    db.add(run)
    db.flush()
    if not policy.safety.automation_enabled:
        run.status, run.completed_at = "completed", utcnow()
        run.summary = {"skipped": "automation disabled in client policy"}
        db.commit()
        return run.summary

    (cs, ce), (bs, be) = evaluation_windows(policy.performance.evaluation_window_days, today)
    current = compute_adset_metrics(db, agency_id, client_id, cs, ce)
    baseline = compute_adset_metrics(db, agency_id, client_id, bs, be)
    geo = location_metrics(db, agency_id, client_id, cs, ce)

    headroom = None
    if policy.daily_spend_limit:
        headroom = to_minor(policy.daily_spend_limit) - _active_budget_total(db, agency_id, client_id)

    findings_out, proposals = [], []
    for adset_id, m in current.items():
        findings = evaluate_adset(m, baseline.get(adset_id), policy, geo.get(adset_id))
        if findings:
            findings_out.append({"adset": m.name, "adset_id": str(adset_id),
                                 "findings": [{"code": f.code, "severity": f.severity, "title": f.title,
                                               "detail": f.detail} for f in findings]})
        adset = db.get(AdSet, adset_id)
        for prop in _proposals_for(m, adset, findings, policy, headroom):
            proposals.append((prop, m, adset))

    proposals.sort(key=lambda x: x[0]["priority"], reverse=True)
    quota = max(policy.budget.max_actions_per_day - actions_used_today(db, agency_id, client_id), 0)
    ttl = timedelta(hours=get_settings().recommendation_ttl_hours)
    created, skipped = [], []
    for prop, m, adset in proposals:
        actionable = prop["action_type"] in EXECUTABLE
        if actionable:
            key = f"{client_id}:{adset.id}:{prop['action_type']}:{ce.isoformat()}"
            pending_same = db.scalar(select(Recommendation.id).where(
                Recommendation.adset_id == adset.id, Recommendation.status.in_(("pending", "info")),
                Recommendation.action_type == prop["action_type"]))
        else:  # several suggestions can wait on one ad set, one per topic
            topic = prop["params"]["topic"]
            key = advice_key(client_id, adset.id, topic, ce)
            pending_same = open_advice(db, adset.id, topic, prop["title"])
        exists = db.scalar(select(Recommendation.id).where(Recommendation.idempotency_key == key))
        if exists or pending_same:
            skipped.append({"title": prop["title"], "why": "already proposed"})
            continue
        if actionable and quota <= 0:
            skipped.append({"title": prop["title"], "why": "daily action quota reached"})
            continue
        rec = Recommendation(
            agency_id=agency_id, client_id=client_id, agent_run_id=run.id, ad_account_id=adset.ad_account_id,
            adset_id=adset.id, action_type=prop["action_type"], params=prop["params"],
            snapshot=snapshot_of(adset), evidence=prop["evidence"], finding_codes=prop["codes"],
            title=prop["title"][:300], reason=prop["reason"], expected_daily_impact=prop["impact"],
            priority=round(prop["priority"], 2), status="pending" if actionable else "info",
            idempotency_key=key, expires_at=utcnow() + ttl,
        )
        db.add(rec)
        db.flush()
        created.append({"id": str(rec.id), "title": rec.title, "action_type": rec.action_type})
        if actionable:
            quota -= 1
        audit(db, agency_id, "recommendation.created", actor_type="agent", actor_id="optimizer",
              resource_type="recommendation", resource_id=rec.id, details={"title": rec.title})

    run.status, run.completed_at = "completed", utcnow()
    run.summary = {
        "window": {"current": [cs.isoformat(), ce.isoformat()], "baseline": [bs.isoformat(), be.isoformat()]},
        "adsets_evaluated": len(current), "findings": findings_out,
        "recommendations_created": created, "skipped": skipped,
    }
    db.commit()
    return run.summary


def expire_stale_recommendations(db: Session) -> int:
    rows = db.scalars(select(Recommendation).where(
        Recommendation.status == "pending", Recommendation.expires_at < utcnow())).all()
    for r in rows:
        r.status = "expired"
    db.commit()
    return len(rows)
