"""Safety Gateway - the ONLY code path that changes anything on Meta.

The AI suggests -> the rulebook decides -> the gateway executes.

On "Approve" it independently re-checks everything (it does not trust the recommendation):
kill switches, permissions, tenant ownership, live Meta state, learning phase, staleness,
change limits, cooldown, daily quota and the account-wide spend cap. Then it executes,
reads the ad set back to verify, and writes an Execution + audit record.

A timeout is never blindly retried: the gateway reads the live state to find out
whether Meta applied the change (reconciliation).
"""
import threading
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.optimizer import EXECUTABLE, _active_budget_total
from app.agents.sync import apply_adset_state
from app.core.audit import audit
from app.core.db import utcnow
from app.meta.base import MetaAuthError, MetaError, MetaTimeoutError, to_int
from app.meta.factory import client_for_connection
from app.models import AdAccount, AdSet, Agency, Execution, MetaConnection, Recommendation
from app.policy.schema import to_minor
from app.policy.service import get_active_policy


class GatewayError(Exception):
    """Request cannot be processed at all (not found / wrong state)."""

    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


# In-process lock per ad account (plus SELECT ... FOR UPDATE on PostgreSQL) so two
# approvals for the same account can never run their checks and writes concurrently.
_locks: dict[uuid.UUID, threading.Lock] = defaultdict(threading.Lock)
_locks_guard = threading.Lock()


def _account_lock(account_id: uuid.UUID) -> threading.Lock:
    with _locks_guard:
        return _locks[account_id]


def _state(raw: dict) -> dict:
    return {
        "status": raw.get("status"),
        "effective_status": raw.get("effective_status"),
        "daily_budget": to_int(raw.get("daily_budget")),
        "learning_status": (raw.get("learning_stage_info") or {}).get("status"),
    }


def _desired(rec: Recommendation) -> dict:
    if rec.action_type == "pause_adset":
        return {"status": "PAUSED"}
    if rec.action_type == "resume_adset":
        return {"status": "ACTIVE"}
    return {"daily_budget": int(rec.params["daily_budget"])}


def _matches(state: dict, desired: dict) -> bool:
    return all(state.get(k) == v for k, v in desired.items())


def reject(db: Session, agency_id: uuid.UUID, rec_id: uuid.UUID, user_id: uuid.UUID, note: str | None) -> Recommendation:
    rec = db.scalar(select(Recommendation).where(Recommendation.id == rec_id, Recommendation.agency_id == agency_id))
    if rec is None:
        raise GatewayError("Recommendation not found", 404)
    if rec.status not in ("pending", "info"):
        raise GatewayError(f"Recommendation is already {rec.status}")
    rec.status = "rejected"
    rec.decided_by, rec.decided_at = user_id, utcnow()
    audit(db, agency_id, "recommendation.rejected", actor_type="user", actor_id=str(user_id),
          resource_type="recommendation", resource_id=rec.id, details={"note": note, "title": rec.title})
    db.commit()
    return rec


def approve_and_execute(db: Session, agency_id: uuid.UUID, rec_id: uuid.UUID, user_id: uuid.UUID) -> dict:
    rec = db.scalar(select(Recommendation).where(Recommendation.id == rec_id, Recommendation.agency_id == agency_id))
    if rec is None:
        raise GatewayError("Recommendation not found", 404)
    if rec.action_type not in EXECUTABLE:
        raise GatewayError("This recommendation is advice only; nothing to execute")

    with _account_lock(rec.ad_account_id):
        acct = db.scalar(select(AdAccount).where(AdAccount.id == rec.ad_account_id).with_for_update())
        db.refresh(rec)
        if rec.status != "pending":
            raise GatewayError(f"Recommendation is already {rec.status}")
        return _execute_locked(db, agency_id, rec, acct, user_id)


def _block(db: Session, rec: Recommendation, checks: list[Check], user_id: uuid.UUID) -> dict:
    rec.status = "blocked"
    rec.policy_result = {"allowed": False, "checks": [asdict(c) for c in checks]}
    rec.decided_by, rec.decided_at = user_id, utcnow()
    failed = [c.name for c in checks if not c.passed]
    audit(db, rec.agency_id, "execution.blocked", actor_type="user", actor_id=str(user_id),
          resource_type="recommendation", resource_id=rec.id, details={"failed_checks": failed, "title": rec.title})
    db.commit()
    return {"status": "blocked", "failed_checks": failed, "checks": [asdict(c) for c in checks]}


def _execute_locked(db: Session, agency_id: uuid.UUID, rec: Recommendation, acct: AdAccount,
                    user_id: uuid.UUID) -> dict:
    checks: list[Check] = []
    agency = db.get(Agency, agency_id)
    policy = get_active_policy(db, agency_id, rec.client_id)
    adset = db.get(AdSet, rec.adset_id) if rec.adset_id else None
    conn = db.get(MetaConnection, acct.connection_id) if acct else None

    # --- 1. Checks that need no Meta call
    checks.append(Check("agency_kill_switch", not agency.kill_switch,
                        "Agency kill switch is ON" if agency.kill_switch else "off"))
    checks.append(Check("client_kill_switch", not policy.safety.kill_switch,
                        "Client kill switch is ON" if policy.safety.kill_switch else "off"))
    not_expired = rec.expires_at is None or rec.expires_at > utcnow()
    checks.append(Check("not_expired", not_expired, "ok" if not_expired else "Recommendation expired; re-run analysis"))
    allowed = {
        "pause_adset": policy.safety.allow_adset_pause,
        "resume_adset": policy.safety.allow_adset_resume,
        "update_budget": policy.safety.allow_budget_changes,
    }[rec.action_type]
    checks.append(Check("action_permitted_by_policy", allowed,
                        "ok" if allowed else f"Client policy does not allow {rec.action_type}"))
    owned = (acct is not None and adset is not None and acct.agency_id == agency_id
             and acct.client_id == rec.client_id and adset.ad_account_id == acct.id and acct.is_active)
    checks.append(Check("tenant_ownership", owned,
                        "ok" if owned else "Ad set/account no longer belongs to this client"))
    conn_ok = conn is not None and conn.status == "active"
    checks.append(Check("meta_connection_active", conn_ok, "ok" if conn_ok else "Meta connection is not active"))
    if not all(c.passed for c in checks):
        return _block(db, rec, checks, user_id)

    # --- 2. Live state from Meta (never trust our copy for a write)
    try:
        meta = client_for_connection(conn)
        live = _state(meta.get_adset(adset.meta_adset_id))
    except MetaAuthError as exc:
        conn.status = "invalid"
        checks.append(Check("meta_read", False, f"Meta token invalid: {exc}"))
        return _block(db, rec, checks, user_id)
    except MetaError as exc:
        checks.append(Check("meta_read", False, f"Could not read live ad set: {exc}"))
        return _block(db, rec, checks, user_id)
    checks.append(Check("meta_read", True, "ok"))

    learning = (live["learning_status"] or "").upper() == "LEARNING"
    checks.append(Check("not_in_learning_phase", not learning,
                        "Ad set is in Meta's learning phase" if learning else "ok"))
    snap = rec.snapshot or {}
    unchanged = live["status"] == snap.get("status") and live["daily_budget"] == snap.get("daily_budget")
    checks.append(Check("state_unchanged_since_analysis", unchanged,
                        "ok" if unchanged else f"Ad set changed since analysis (now {live['status']}, "
                                               f"budget {live['daily_budget']}); re-run analysis"))

    b = policy.budget
    if rec.action_type == "update_budget":
        current, new = live["daily_budget"], int(rec.params["daily_budget"])
        if not current:
            checks.append(Check("budget_change_within_limits", False, "Ad set has no daily budget (campaign budget?)"))
        else:
            pct = (new - current) / current * 100
            ok = -b.max_decrease_percent - 0.01 <= pct <= b.max_increase_percent + 0.01
            checks.append(Check("budget_change_within_limits", ok,
                                f"{pct:+.1f}% (allowed -{b.max_decrease_percent}% / +{b.max_increase_percent}%)"))
            ok_min = new >= to_minor(b.min_daily_budget)
            checks.append(Check("min_daily_budget", ok_min,
                                "ok" if ok_min else f"Below minimum daily budget Rs {b.min_daily_budget:,.0f}"))
            if policy.daily_spend_limit and new > current:
                total = _active_budget_total(db, agency_id, rec.client_id) - current + new
                ok_cap = total <= to_minor(policy.daily_spend_limit)
                checks.append(Check("account_daily_spend_limit", ok_cap,
                                    f"Total active budgets would be Rs {total / 100:,.0f} "
                                    f"(limit Rs {policy.daily_spend_limit:,.0f})"))

    since = utcnow() - timedelta(hours=b.cooldown_hours)
    recent = db.scalar(select(func.count(Execution.id)).where(
        Execution.adset_id == adset.id, Execution.status == "succeeded", Execution.executed_at >= since))
    checks.append(Check("cooldown", not recent,
                        "ok" if not recent else f"Ad set was changed in the last {b.cooldown_hours}h"))
    day_count = db.scalar(select(func.count(Execution.id)).where(
        Execution.client_id == rec.client_id, Execution.status == "succeeded",
        Execution.executed_at >= utcnow() - timedelta(hours=24))) or 0
    checks.append(Check("daily_action_quota", day_count < b.max_actions_per_day,
                        f"{day_count} of {b.max_actions_per_day} actions used in the last 24h"))

    if not all(c.passed for c in checks):
        return _block(db, rec, checks, user_id)

    # --- 3. Execute, then verify by reading back
    desired = _desired(rec)
    request = {"adset": adset.meta_adset_id, **desired}
    error, reconciled = None, False
    try:
        meta.update_adset(adset.meta_adset_id, **desired)
    except MetaTimeoutError as exc:
        reconciled, error = True, f"Timeout: {exc}. Reconciled by reading live state."
    except MetaAuthError as exc:
        conn.status, error = "invalid", f"Meta token invalid: {exc}"
    except MetaError as exc:
        error = f"Meta rejected the change: {exc}"

    after = None
    try:
        after = _state(meta.get_adset(adset.meta_adset_id))
    except MetaError as exc:
        error = (error + " | " if error else "") + f"Read-back failed: {exc}"

    if after is not None and _matches(after, desired):
        status = "succeeded"
    elif after is None:
        status = "unverified"  # we don't know - must be checked before any retry
    else:
        status = "failed"
        if reconciled:
            error += " Change was NOT applied; safe to retry."

    execution = Execution(
        agency_id=agency_id, client_id=rec.client_id, recommendation_id=rec.id, adset_id=adset.id,
        action_type=rec.action_type, request=request, before_state=live, after_state=after,
        status=status, reconciled=reconciled, error=error, executed_by=user_id,
    )
    db.add(execution)
    if after is not None:
        apply_adset_state(adset, {
            "name": adset.name, "status": after["status"], "effective_status": after["effective_status"],
            "daily_budget": after["daily_budget"], "lifetime_budget": adset.lifetime_budget,
            "learning_stage_info": {"status": after["learning_status"]},
        })
    rec.status = "executed" if status == "succeeded" else "failed"
    rec.policy_result = {"allowed": True, "checks": [asdict(c) for c in checks]}
    rec.decided_by, rec.decided_at = user_id, utcnow()
    db.flush()
    audit(db, agency_id, f"execution.{status}", actor_type="user", actor_id=str(user_id),
          resource_type="execution", resource_id=execution.id,
          details={"recommendation": str(rec.id), "title": rec.title, "request": request,
                   "before": live, "after": after, "error": error})
    db.commit()
    return {"status": status, "execution_id": str(execution.id), "before": live, "after": after,
            "error": error, "checks": [asdict(c) for c in checks]}
