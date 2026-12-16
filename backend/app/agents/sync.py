"""Agent 1 - Data Sync Agent (code, no AI).

Pulls campaigns, ad sets, ads, daily insights (per ad set, per ad and per region) from Meta.
Replaces: opening Ads Manager for every account and exporting numbers by hand.
"""
import logging
import uuid
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.config import get_settings
from app.core.db import utcnow
from app.meta.base import MetaAuthError, MetaClient, leads_from_actions, to_float, to_int
from app.meta.factory import client_for_connection
from app.models import Ad, AdAccount, AdSet, AgentRun, Campaign, DailyInsight, GeoInsight, MetaConnection

log = logging.getLogger(__name__)


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def discover_ad_accounts(db: Session, conn: MetaConnection) -> list[AdAccount]:
    """Store every ad account the connection can see. New accounts start unmapped (client_id NULL)."""
    meta = client_for_connection(conn)
    found: list[AdAccount] = []
    for raw in meta.get_ad_accounts():
        acct = db.scalar(
            select(AdAccount).where(AdAccount.agency_id == conn.agency_id, AdAccount.meta_account_id == raw["id"])
        )
        if acct is None:
            acct = AdAccount(agency_id=conn.agency_id, connection_id=conn.id, meta_account_id=raw["id"])
            db.add(acct)
        acct.connection_id = conn.id
        acct.name = raw.get("name")
        acct.currency = raw.get("currency")
        acct.timezone = raw.get("timezone_name")
        acct.account_status = to_int(raw.get("account_status"))
        found.append(acct)
    db.flush()
    return found


def _sync_structure(db: Session, meta: MetaClient, acct: AdAccount) -> dict:
    now = utcnow()
    campaigns: dict[str, Campaign] = {
        c.meta_campaign_id: c
        for c in db.scalars(select(Campaign).where(Campaign.ad_account_id == acct.id))
    }
    for raw in meta.get_campaigns(acct.meta_account_id):
        c = campaigns.get(raw["id"])
        if c is None:
            c = Campaign(agency_id=acct.agency_id, ad_account_id=acct.id, meta_campaign_id=raw["id"])
            db.add(c)
            campaigns[raw["id"]] = c
        c.name = raw.get("name")
        c.objective = raw.get("objective")
        c.status = raw.get("status")
        c.effective_status = raw.get("effective_status")
        c.daily_budget = to_int(raw.get("daily_budget"))
        c.synced_at = now
    db.flush()

    adsets: dict[str, AdSet] = {
        a.meta_adset_id: a for a in db.scalars(select(AdSet).where(AdSet.ad_account_id == acct.id))
    }
    n_adsets = 0
    for raw in meta.get_adsets(acct.meta_account_id):
        campaign = campaigns.get(str(raw.get("campaign_id")))
        if campaign is None:
            continue
        a = adsets.get(raw["id"])
        if a is None:
            a = AdSet(agency_id=acct.agency_id, ad_account_id=acct.id, campaign_id=campaign.id, meta_adset_id=raw["id"])
            db.add(a)
            adsets[raw["id"]] = a
        apply_adset_state(a, raw)
        a.campaign_id = campaign.id
        a.optimization_goal = raw.get("optimization_goal")
        a.targeting = raw.get("targeting")
        a.meta_created_time = _parse_time(raw.get("created_time"))
        a.synced_at = now
        n_adsets += 1
    db.flush()

    ads = {x.meta_ad_id: x for x in db.scalars(select(Ad).where(Ad.ad_account_id == acct.id))}
    n_ads = 0
    for raw in meta.get_ads(acct.meta_account_id):
        adset = adsets.get(str(raw.get("adset_id")))
        if adset is None:
            continue
        ad = ads.get(raw["id"])
        if ad is None:
            ad = Ad(agency_id=acct.agency_id, ad_account_id=acct.id, adset_id=adset.id, meta_ad_id=raw["id"])
            db.add(ad)
            ads[raw["id"]] = ad
        ad.adset_id = adset.id
        ad.name = raw.get("name")
        ad.status = raw.get("status")
        ad.effective_status = raw.get("effective_status")
        ad.creative_id = (raw.get("creative") or {}).get("id")
        ad.synced_at = now
        n_ads += 1
    db.flush()
    return {"campaigns": len(campaigns), "adsets": n_adsets, "ads": n_ads}


def apply_adset_state(a: AdSet, raw: dict) -> None:
    """Copy the fields the gateway compares (status, budget, learning) from a Graph ad set object."""
    a.name = raw.get("name", a.name)
    a.status = raw.get("status")
    a.effective_status = raw.get("effective_status")
    a.daily_budget = to_int(raw.get("daily_budget"))
    a.lifetime_budget = to_int(raw.get("lifetime_budget"))
    a.learning_status = (raw.get("learning_stage_info") or {}).get("status")


def _sync_insights(db: Session, meta: MetaClient, acct: AdAccount, since: date, until: date,
                   level: str = "adset") -> int:
    """Daily rows per ad set (used by the rules) or per ad (used by the Investigator agent)."""
    adsets = {a.meta_adset_id: a for a in db.scalars(select(AdSet).where(AdSet.ad_account_id == acct.id))}
    existing = {
        (r.meta_object_id, r.date): r
        for r in db.scalars(
            select(DailyInsight).where(
                DailyInsight.ad_account_id == acct.id,
                DailyInsight.level == level,
                DailyInsight.date >= since,
                DailyInsight.date <= until,
            )
        )
    }
    now = utcnow()
    n = 0
    for raw in meta.get_insights(acct.meta_account_id, level, since, until):
        meta_adset_id = str(raw.get("adset_id"))
        object_id = meta_adset_id if level == "adset" else str(raw.get("ad_id"))
        day = date.fromisoformat(raw["date_start"])
        row = existing.get((object_id, day))
        if row is None:
            row = DailyInsight(
                agency_id=acct.agency_id, ad_account_id=acct.id, level=level,
                meta_object_id=object_id, date=day,
            )
            db.add(row)
            existing[(object_id, day)] = row
        adset = adsets.get(meta_adset_id)
        row.adset_id = adset.id if adset else None
        row.spend = to_float(raw.get("spend"), 0.0)
        row.impressions = to_int(raw.get("impressions"), 0)
        row.reach = to_int(raw.get("reach"), 0)
        row.clicks = to_int(raw.get("clicks"), 0)
        row.leads = leads_from_actions(raw.get("actions"))
        row.frequency = to_float(raw.get("frequency"))
        row.fetched_at = now
        n += 1
    db.flush()
    return n


def _sync_geo_insights(db: Session, meta: MetaClient, acct: AdAccount, since: date, until: date) -> int:
    """Daily spend and leads per ad set per region. Replaces the window's rows, so a re-sync is exact."""
    raw_rows = meta.get_geo_insights(acct.meta_account_id, since, until)  # fetch first: nothing deleted on error
    adsets = {a.meta_adset_id: a for a in db.scalars(select(AdSet).where(AdSet.ad_account_id == acct.id))}
    db.execute(delete(GeoInsight).where(GeoInsight.ad_account_id == acct.id, GeoInsight.dimension == "region",
                                        GeoInsight.date >= since, GeoInsight.date <= until))
    now = utcnow()
    merged: dict[tuple[str, date, str], GeoInsight] = {}
    for raw in raw_rows:
        meta_adset_id = str(raw.get("adset_id"))
        location = str(raw.get("region") or "Unknown").strip()[:200] or "Unknown"
        day = date.fromisoformat(raw["date_start"])
        key = (meta_adset_id, day, location)
        row = merged.get(key)
        if row is None:  # Meta can split one name over two rows; add them up
            adset = adsets.get(meta_adset_id)
            row = GeoInsight(agency_id=acct.agency_id, ad_account_id=acct.id, adset_id=adset.id if adset else None,
                             meta_adset_id=meta_adset_id, date=day, dimension="region", location=location,
                             spend=0.0, impressions=0, reach=0, clicks=0, leads=0, fetched_at=now)
            merged[key] = row
            db.add(row)
        row.spend = float(row.spend or 0) + to_float(raw.get("spend"), 0.0)
        row.impressions = (row.impressions or 0) + to_int(raw.get("impressions"), 0)
        row.reach = (row.reach or 0) + to_int(raw.get("reach"), 0)
        row.clicks = (row.clicks or 0) + to_int(raw.get("clicks"), 0)
        row.leads = (row.leads or 0) + leads_from_actions(raw.get("actions"))
    db.flush()
    return len(merged)


def sync_account(db: Session, acct: AdAccount, *, days: int | None = None, trigger: str = "schedule") -> dict:
    """Sync one ad account. Commits on success; marks the connection invalid on auth errors."""
    s = get_settings()
    if days is None:
        days = s.insights_sync_days if acct.last_synced_at else s.insights_initial_days
    run = AgentRun(agency_id=acct.agency_id, client_id=acct.client_id, agent="sync", trigger=trigger)
    db.add(run)
    db.flush()
    conn = db.get(MetaConnection, acct.connection_id)
    try:
        meta = client_for_connection(conn)
        structure = _sync_structure(db, meta, acct)
        until = date.today()
        since = until - timedelta(days=days)
        n_insights = _sync_insights(db, meta, acct, since, until)
        try:  # per-ad rows only feed the Investigator agent: a failure here must not fail the sync
            n_ad_insights = _sync_insights(db, meta, acct, since, until, level="ad")
        except MetaAuthError:
            raise
        except Exception as exc:
            log.warning("Ad-level insights failed for %s: %s", acct.meta_account_id, exc)
            n_ad_insights = None
        try:  # region rows only feed the location checks: same rule as above
            n_geo = _sync_geo_insights(db, meta, acct, since, until)
        except MetaAuthError:
            raise
        except Exception as exc:
            log.warning("Region insights failed for %s: %s", acct.meta_account_id, exc)
            n_geo = None
        acct.last_synced_at = utcnow()
        run.status = "completed"
        run.summary = {"account": acct.meta_account_id, **structure, "insight_rows": n_insights,
                       "ad_insight_rows": n_ad_insights, "geo_insight_rows": n_geo,
                       "since": since.isoformat(), "until": until.isoformat()}
    except MetaAuthError as exc:
        db.rollback()
        conn = db.get(MetaConnection, acct.connection_id)
        conn.status = "invalid"
        audit(db, acct.agency_id, "meta.connection_invalid", actor_type="agent", actor_id="sync",
              resource_type="meta_connection", resource_id=conn.id, details={"error": str(exc)})
        run = AgentRun(agency_id=acct.agency_id, client_id=acct.client_id, agent="sync", trigger=trigger,
                       status="failed", error=f"Meta auth error: {exc}")
        db.add(run)
    except Exception as exc:  # keep one failing account from stopping the others
        log.exception("Sync failed for %s", acct.meta_account_id)
        db.rollback()
        run = AgentRun(agency_id=acct.agency_id, client_id=acct.client_id, agent="sync", trigger=trigger,
                       status="failed", error=str(exc)[:2000])
        db.add(run)
    run.completed_at = utcnow()
    db.commit()
    return {"status": run.status, **(run.summary or {}), "error": run.error}


def sync_client(db: Session, agency_id: uuid.UUID, client_id: uuid.UUID, **kwargs) -> list[dict]:
    accounts = db.scalars(
        select(AdAccount).where(
            AdAccount.agency_id == agency_id, AdAccount.client_id == client_id, AdAccount.is_active.is_(True)
        )
    ).all()
    return [sync_account(db, a, **kwargs) for a in accounts]


def sync_all(db: Session, trigger: str = "schedule") -> list[dict]:
    accounts = db.scalars(
        select(AdAccount).where(AdAccount.client_id.is_not(None), AdAccount.is_active.is_(True))
    ).all()
    return [sync_account(db, a, trigger=trigger) for a in accounts]
