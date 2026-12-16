"""Deterministic KPI calculations. The LLM never calculates numbers - it only explains these."""
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.lead_quality import QUALIFIED_STATUSES
from app.models import AdAccount, AdSet, Campaign, DailyInsight, Lead


@dataclass
class AdSetMetrics:
    adset_id: uuid.UUID
    meta_adset_id: str
    name: str
    campaign_name: str | None
    ad_account_id: uuid.UUID
    status: str | None
    effective_status: str | None
    learning_status: str | None
    daily_budget_minor: int | None
    lifetime_budget_minor: int | None
    meta_created_time: datetime | None
    spend: float = 0.0
    impressions: int = 0
    reach: int = 0
    clicks: int = 0
    leads: int = 0  # as reported by Meta
    days_with_data: int = 0
    _freq_x_impr: float = field(default=0.0, repr=False)
    # from our own lead records
    leads_captured: int = 0
    reviewed: int = 0
    qualified: int = 0
    junk: int = 0
    converted: int = 0
    suspected_junk: int = 0

    @property
    def cpl(self) -> float | None:
        return self.spend / self.leads if self.leads > 0 else None

    @property
    def ctr(self) -> float | None:
        return self.clicks / self.impressions if self.impressions > 0 else None

    @property
    def cpc(self) -> float | None:
        return self.spend / self.clicks if self.clicks > 0 else None

    @property
    def frequency(self) -> float | None:
        # Impression-weighted average of daily frequency (approximation of window frequency).
        return self._freq_x_impr / self.impressions if self.impressions > 0 and self._freq_x_impr else None

    @property
    def avg_daily_spend(self) -> float:
        return self.spend / self.days_with_data if self.days_with_data else 0.0

    @property
    def qualify_rate(self) -> float | None:
        return self.qualified / self.reviewed if self.reviewed else None

    @property
    def junk_rate(self) -> float | None:
        return self.junk / self.reviewed if self.reviewed else None

    @property
    def qualified_cpl(self) -> float | None:
        """Cost per qualified lead, estimated as CPL / qualify-rate of reviewed leads."""
        rate = self.qualify_rate
        if self.cpl is None or not rate:
            return None
        return self.cpl / rate

    @property
    def is_active(self) -> bool:
        return (self.effective_status or self.status) == "ACTIVE"

    @property
    def is_learning(self) -> bool:
        return (self.learning_status or "").upper() == "LEARNING"

    def to_dict(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if not k.startswith("_")}
        d["adset_id"] = str(self.adset_id)
        d["ad_account_id"] = str(self.ad_account_id)
        d["meta_created_time"] = self.meta_created_time.isoformat() if self.meta_created_time else None
        for p in ("cpl", "ctr", "cpc", "frequency", "avg_daily_spend", "qualify_rate", "junk_rate", "qualified_cpl"):
            v = getattr(self, p)
            d[p] = round(v, 4) if isinstance(v, float) else v
        d["spend"] = round(self.spend, 2)
        d["daily_budget"] = self.daily_budget_minor / 100 if self.daily_budget_minor is not None else None
        return d


def evaluation_windows(window_days: int, today: date | None = None) -> tuple[tuple[date, date], tuple[date, date]]:
    """Current window = the last N complete days; baseline = the N days before that."""
    today = today or date.today()
    cur_end = today - timedelta(days=1)
    cur_start = cur_end - timedelta(days=window_days - 1)
    base_end = cur_start - timedelta(days=1)
    base_start = base_end - timedelta(days=window_days - 1)
    return (cur_start, cur_end), (base_start, base_end)


def compute_adset_metrics(
    db: Session, agency_id: uuid.UUID, client_id: uuid.UUID, start: date, end: date
) -> dict[uuid.UUID, AdSetMetrics]:
    rows = db.execute(
        select(AdSet, Campaign.name)
        .join(AdAccount, AdAccount.id == AdSet.ad_account_id)
        .join(Campaign, Campaign.id == AdSet.campaign_id)
        .where(AdAccount.agency_id == agency_id, AdAccount.client_id == client_id)
    ).all()
    out: dict[uuid.UUID, AdSetMetrics] = {}
    for adset, campaign_name in rows:
        out[adset.id] = AdSetMetrics(
            adset_id=adset.id, meta_adset_id=adset.meta_adset_id, name=adset.name or adset.meta_adset_id,
            campaign_name=campaign_name, ad_account_id=adset.ad_account_id, status=adset.status,
            effective_status=adset.effective_status, learning_status=adset.learning_status,
            daily_budget_minor=adset.daily_budget, lifetime_budget_minor=adset.lifetime_budget,
            meta_created_time=adset.meta_created_time,
        )
    if not out:
        return out

    ins = db.execute(
        select(
            DailyInsight.adset_id,
            func.sum(DailyInsight.spend),
            func.sum(DailyInsight.impressions),
            func.sum(DailyInsight.reach),
            func.sum(DailyInsight.clicks),
            func.sum(DailyInsight.leads),
            func.count(DailyInsight.id),
            func.sum(func.coalesce(DailyInsight.frequency, 0) * DailyInsight.impressions),
        )
        .where(
            DailyInsight.adset_id.in_(out.keys()),
            DailyInsight.level == "adset",
            DailyInsight.date >= start,
            DailyInsight.date <= end,
        )
        .group_by(DailyInsight.adset_id)
    ).all()
    for adset_id, spend, impr, reach, clicks, leads, n_days, fxi in ins:
        m = out[adset_id]
        m.spend = float(spend or 0)
        m.impressions = int(impr or 0)
        m.reach = int(reach or 0)
        m.clicks = int(clicks or 0)
        m.leads = int(leads or 0)
        m.days_with_data = int(n_days or 0)
        m._freq_x_impr = float(fxi or 0)

    start_dt = datetime.combine(start, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    lead_rows = db.execute(
        select(Lead.adset_id, Lead.status, Lead.is_junk_suspected, func.count(Lead.id))
        .where(
            Lead.agency_id == agency_id,
            Lead.adset_id.in_(out.keys()),
            Lead.created_time >= start_dt,
            Lead.created_time < end_dt,
        )
        .group_by(Lead.adset_id, Lead.status, Lead.is_junk_suspected)
    ).all()
    for adset_id, status, suspected, n in lead_rows:
        m = out[adset_id]
        m.leads_captured += n
        if suspected:
            m.suspected_junk += n
        if status in QUALIFIED_STATUSES:
            m.qualified += n
            m.reviewed += n
        elif status == "junk":
            m.junk += n
            m.reviewed += n
        if status == "converted":
            m.converted += n
    return out


def totals(metrics: list[AdSetMetrics]) -> dict:
    spend = sum(m.spend for m in metrics)
    leads = sum(m.leads for m in metrics)
    clicks = sum(m.clicks for m in metrics)
    impressions = sum(m.impressions for m in metrics)
    reviewed = sum(m.reviewed for m in metrics)
    qualified = sum(m.qualified for m in metrics)
    cpl = spend / leads if leads else None
    qrate = qualified / reviewed if reviewed else None
    return {
        "spend": round(spend, 2),
        "leads": leads,
        "cpl": round(cpl, 2) if cpl else None,
        "clicks": clicks,
        "impressions": impressions,
        "ctr": round(clicks / impressions, 4) if impressions else None,
        "leads_captured": sum(m.leads_captured for m in metrics),
        "reviewed": reviewed,
        "qualified": qualified,
        "junk": sum(m.junk for m in metrics),
        "converted": sum(m.converted for m in metrics),
        "qualified_cpl": round(cpl / qrate, 2) if cpl and qrate else None,
    }
