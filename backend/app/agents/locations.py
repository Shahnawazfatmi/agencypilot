"""Location analysis (code, no AI): where the money goes and where the leads come from.

Two independent signals:
  * Meta's region breakdown - spend and leads per region for each ad set. Meta *estimates* the
    region from where people were, so it is a good guide but not exact.
  * Lead-form city - what people typed in the form. With the sales team's feedback it shows
    lead quality by city.

A location is flagged only when ALL of these hold, so a few unlucky days never trigger it:
  * the ad set delivers in two or more locations and the region numbers cover its leads,
  * enough was spent there (policy: min_spend_per_location),
  * its cost per lead is far above the rest of the same ad set (policy: cpl_ratio_to_flag) and
    above the client's target,
  * the gap is too big to be chance (Poisson test at 5%),
  * it is not "Unknown" and not on the client's protected list.
"""
import math
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.lead_quality import QUALIFIED_STATUSES
from app.models import AdAccount, GeoInsight, Lead
from app.policy.schema import ClientPolicyModel

MAX_P_VALUE = 0.05  # chance of seeing this few leads if the location were as good as the rest
MIN_LEAD_COVERAGE = 0.8  # region rows must account for >= 80% of the ad set's leads to be trusted
UNKNOWN_LOCATIONS = {"", "unknown", "other", "(not set)"}


def poisson_cdf(k: int, lam: float) -> float:
    """P(X <= k) for X ~ Poisson(lam), in log space so large lam does not underflow."""
    if lam <= 0:
        return 1.0
    if k < 0:
        return 0.0
    log_lam = math.log(lam)
    return min(1.0, sum(math.exp(-lam + i * log_lam - math.lgamma(i + 1)) for i in range(int(k) + 1)))


@dataclass
class LocationStats:
    location: str
    spend: float = 0.0
    impressions: int = 0
    clicks: int = 0
    leads: int = 0
    # filled in by assess_locations()
    share_of_spend: float | None = None
    rest_cpl: float | None = None
    expected_leads: float | None = None
    p_value: float | None = None
    significantly_worse: bool = False
    protected: bool = False

    @property
    def cpl(self) -> float | None:
        return self.spend / self.leads if self.leads else None

    @property
    def ctr(self) -> float | None:
        return self.clicks / self.impressions if self.impressions else None

    @property
    def flagged(self) -> bool:
        return self.significantly_worse and not self.protected

    @property
    def wasted_spend(self) -> float | None:
        """Spend above what the same leads would have cost in the rest of the ad set."""
        if self.rest_cpl is None:
            return None
        return max(self.spend - self.leads * self.rest_cpl, 0.0)

    def to_dict(self) -> dict:
        def r(x, nd=2):
            return round(x, nd) if isinstance(x, float) else x

        return {
            "location": self.location, "spend": r(self.spend), "impressions": self.impressions,
            "clicks": self.clicks, "leads": self.leads, "cpl": r(self.cpl), "ctr": r(self.ctr, 4),
            "share_of_spend": r(self.share_of_spend, 4), "rest_cpl": r(self.rest_cpl),
            "expected_leads": r(self.expected_leads, 1), "p_value": r(self.p_value, 4),
            "significantly_worse": self.significantly_worse, "protected": self.protected,
            "flagged": self.flagged, "wasted_spend": r(self.wasted_spend),
        }


@dataclass
class LocationAssessment:
    locations: list[LocationStats]
    lead_coverage: float | None  # region leads / ad set leads (None when the ad set has no leads)
    complete: bool  # region lead numbers can be trusted for this ad set
    note: str | None = None

    @property
    def flagged(self) -> list[LocationStats]:
        return [x for x in self.locations if x.flagged]


def location_metrics(db: Session, agency_id: uuid.UUID, client_id: uuid.UUID, start: date, end: date,
                     adset_ids: list[uuid.UUID] | None = None) -> dict[uuid.UUID, list[LocationStats]]:
    """Region totals per ad set for the window, biggest spend first."""
    q = (select(GeoInsight.adset_id, GeoInsight.location, func.sum(GeoInsight.spend),
                func.sum(GeoInsight.impressions), func.sum(GeoInsight.clicks), func.sum(GeoInsight.leads))
         .join(AdAccount, AdAccount.id == GeoInsight.ad_account_id)
         .where(AdAccount.agency_id == agency_id, AdAccount.client_id == client_id,
                GeoInsight.agency_id == agency_id, GeoInsight.dimension == "region",
                GeoInsight.adset_id.is_not(None), GeoInsight.date >= start, GeoInsight.date <= end)
         .group_by(GeoInsight.adset_id, GeoInsight.location))
    if adset_ids is not None:
        q = q.where(GeoInsight.adset_id.in_(adset_ids))
    out: dict[uuid.UUID, list[LocationStats]] = {}
    for adset_id, location, spend, impr, clicks, leads in db.execute(q).all():
        out.setdefault(adset_id, []).append(LocationStats(
            location=location, spend=float(spend or 0), impressions=int(impr or 0),
            clicks=int(clicks or 0), leads=int(leads or 0)))
    for locs in out.values():
        locs.sort(key=lambda x: (-x.spend, x.location))
    return out


def merge_locations(groups: list[list[LocationStats]]) -> list[LocationStats]:
    """Add up the same location across ad sets (for client-wide views). No flags: those are per ad set."""
    merged: dict[str, LocationStats] = {}
    for locs in groups:
        for x in locs:
            m = merged.setdefault(x.location, LocationStats(location=x.location))
            m.spend += x.spend
            m.impressions += x.impressions
            m.clicks += x.clicks
            m.leads += x.leads
    total = sum(x.spend for x in merged.values())
    for m in merged.values():
        m.share_of_spend = m.spend / total if total else None
    return sorted(merged.values(), key=lambda x: (-x.spend, x.location))


def assess_locations(locs: list[LocationStats], adset_leads: int, policy: ClientPolicyModel) -> LocationAssessment:
    """Compare every location with the rest of the SAME ad set and mark the ones that are clearly worse."""
    rules, perf = policy.locations, policy.performance
    protected = {p.strip().lower() for p in rules.protected_locations if p.strip()}
    total_spend = sum(x.spend for x in locs)
    total_leads = sum(x.leads for x in locs)
    coverage = total_leads / adset_leads if adset_leads else None
    complete = adset_leads == 0 or (coverage is not None and coverage >= MIN_LEAD_COVERAGE)
    note = None
    if not complete:
        note = (f"Meta's region numbers only cover {total_leads} of this ad set's {adset_leads} leads, "
                "so locations are not judged on cost per lead.")
    with_spend = [x for x in locs if x.spend > 0]
    for x in locs:
        x.share_of_spend = x.spend / total_spend if total_spend else None
        x.protected = x.location.strip().lower() in protected
        rest_spend, rest_leads = total_spend - x.spend, total_leads - x.leads
        if rest_leads < perf.min_leads_for_cpl_decision or rest_spend <= 0:
            continue  # the rest of the ad set has no reliable cost per lead to compare with
        x.rest_cpl = rest_spend / rest_leads
        x.expected_leads = x.spend / x.rest_cpl
        x.p_value = poisson_cdf(x.leads, x.expected_leads)
        much_worse = x.leads == 0 or x.cpl >= rules.cpl_ratio_to_flag * x.rest_cpl
        above_target = x.leads == 0 or x.cpl > perf.target_cpl
        x.significantly_worse = (
            rules.enabled and complete and len(with_spend) >= 2
            and x.location.strip().lower() not in UNKNOWN_LOCATIONS
            and x.spend >= rules.min_spend_per_location
            and much_worse and above_target and x.p_value <= MAX_P_VALUE
        )
    return LocationAssessment(locations=locs, lead_coverage=coverage, complete=complete, note=note)


def lead_cities(db: Session, agency_id: uuid.UUID, client_id: uuid.UUID, start: date, end: date,
                adset_id: uuid.UUID | None = None, limit: int = 12) -> list[dict]:
    """What leads typed as their city, with sales feedback per city. Counts only, never contact details."""
    start_dt = datetime.combine(start, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    q = (select(Lead.city, Lead.status, Lead.is_junk_suspected, func.count(Lead.id))
         .where(Lead.agency_id == agency_id, Lead.client_id == client_id,
                Lead.created_time >= start_dt, Lead.created_time < end_dt)
         .group_by(Lead.city, Lead.status, Lead.is_junk_suspected))
    if adset_id is not None:
        q = q.where(Lead.adset_id == adset_id)
    cities: dict[str, dict] = {}
    for city, status, suspected, n in db.execute(q).all():
        name = city or "(no answer)"
        d = cities.setdefault(name, {"city": name, "leads": 0, "reviewed": 0, "qualified": 0, "junk": 0,
                                     "suspected_junk": 0})
        d["leads"] += n
        d["suspected_junk"] += n if suspected else 0
        if status in QUALIFIED_STATUSES:
            d["qualified"] += n
            d["reviewed"] += n
        elif status == "junk":
            d["junk"] += n
            d["reviewed"] += n
    rows = sorted(cities.values(), key=lambda d: (-d["leads"], d["city"]))[:limit]
    for d in rows:
        d["junk_rate"] = round(d["junk"] / d["reviewed"], 4) if d["reviewed"] else None
        d["qualify_rate"] = round(d["qualified"] / d["reviewed"], 4) if d["reviewed"] else None
    return rows


def targeted_locations(targeting: dict | None) -> dict:
    """Locations an ad set targets and excludes, from its Meta targeting spec."""
    geo = (targeting or {}).get("geo_locations") or {}
    excl = (targeting or {}).get("excluded_geo_locations") or {}

    def names(g: dict) -> list[str]:
        out = list(g.get("countries") or [])
        out += [r.get("name") or str(r.get("key")) for r in g.get("regions") or []]
        out += [c.get("name") or str(c.get("key")) for c in g.get("cities") or []]
        return out[:20]

    return {"targeted": names(geo), "excluded": names(excl)}
