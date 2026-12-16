"""In-memory Meta simulator, used for development, demos and tests (META_MODE=fake).

It returns data in the same shape as the Graph API, so the sync code is identical
for fake and live mode. The world is deterministic (fixed random seed) and contains
ad sets with typical real-life patterns: efficient, fatigued, expensive, zero-lead,
learning, spiking, low-data and paused.
"""
import copy
import math
import random
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from app.meta.base import MetaAuthError, MetaError, MetaNotFoundError, MetaTimeoutError

VALID_TOKEN_PREFIX = "fake-"
EXPIRED_TOKEN = "fake-expired"
CPM_RS = 180.0  # cost per 1000 impressions


@dataclass
class Profile:
    adset_id: str
    name: str
    account: str
    campaign: str
    budget_rs: int
    cpl: float  # last 7 days
    cpl_prev: float  # days 8-30
    ctr: float
    ctr_prev: float
    freq: float
    freq_prev: float
    qualify_rate: float = 0.35  # share of leads the sales team qualifies
    junk_rate: float = 0.15
    status: str = "ACTIVE"
    learning: bool = False
    age_days: int = 60
    zero_leads_recent: bool = False
    # Last 7 days, per ad: (spend share, leads share, clicks share, frequency factor).
    # Lets one ad wear out while the other stays healthy (days 8-30 always use the default split).
    ad_mix: tuple = ((0.6, 0.6, 0.6, 1.0), (0.4, 0.4, 0.4, 1.0))
    # Targeted regions: (name, spend share, leads share, junk factor for the demo's lead-form answers).
    regions: tuple = (("Delhi", 1.0, 1.0, 1.0),)


DEFAULT_AD_MIX = ((0.6, 0.6, 0.6, 1.0), (0.4, 0.4, 0.4, 1.0))

# Region keys are made up for the simulator; real keys come from Meta's targeting search.
REGION_KEYS = {"Haryana": "9001", "Delhi": "9002", "Uttar Pradesh": "9003", "Maharashtra": "9004",
               "Gujarat": "9005", "Karnataka": "9006", "Rajasthan": "9007"}
# What leads from each region type into the form's "city" question (used by the demo).
REGION_CITIES = {"Haryana": ["Gurgaon", "Faridabad"], "Delhi": ["Delhi"], "Uttar Pradesh": ["Noida", "Ghaziabad"],
                 "Maharashtra": ["Mumbai", "Pune", "Thane"], "Gujarat": ["Ahmedabad", "Surat"],
                 "Karnataka": ["Bangalore", "Mysore"], "Rajasthan": ["Jaipur"]}


ACCOUNTS = [
    {"id": "act_1001", "account_id": "1001", "name": "Sunrise Realty", "currency": "INR",
     "timezone_name": "Asia/Kolkata", "account_status": 1},
    {"id": "act_1002", "account_id": "1002", "name": "BrightPath Education", "currency": "INR",
     "timezone_name": "Asia/Kolkata", "account_status": 1},
    {"id": "act_1003", "account_id": "1003", "name": "CarePlus Clinics", "currency": "INR",
     "timezone_name": "Asia/Kolkata", "account_status": 1},
]

CAMPAIGNS = [
    {"id": "101", "account": "act_1001", "name": "Gurgaon Projects - Leads"},
    {"id": "102", "account": "act_1001", "name": "Noida Projects - Leads"},
    {"id": "201", "account": "act_1002", "name": "Admissions 2027 - Leads"},
    {"id": "301", "account": "act_1003", "name": "Consultation Leads"},
]

PROFILES = [
    # Sunrise Realty
    Profile("1011", "Gurgaon - Carousel", "act_1001", "101", 2000, 170, 180, 0.018, 0.018, 1.6, 1.5, 0.45, 0.10,
            regions=(("Haryana", 0.7, 0.7, 1.0), ("Delhi", 0.3, 0.3, 1.0))),
    Profile("1012", "Gurgaon - Video 1", "act_1001", "101", 1500, 290, 230, 0.009, 0.015, 4.3, 2.2, 0.30, 0.20,
            ad_mix=((0.75, 0.5, 0.55, 1.3), (0.25, 0.5, 0.45, 0.5)),  # ad 1 worn out, ad 2 healthy
            regions=(("Haryana", 0.65, 0.65, 1.0), ("Delhi", 0.35, 0.35, 1.0))),
    Profile("1013", "Noida - Video 2", "act_1001", "102", 1200, 520, 480, 0.011, 0.012, 2.0, 1.9, 0.08, 0.70,
            regions=(("Uttar Pradesh", 0.6, 0.6, 1.0), ("Delhi", 0.4, 0.4, 1.0))),
    Profile("1014", "Noida - Image", "act_1001", "102", 800, 350, 350, 0.012, 0.013, 1.8, 1.7, 0.30, 0.20,
            zero_leads_recent=True, regions=(("Uttar Pradesh", 0.7, 0.7, 1.0), ("Delhi", 0.3, 0.3, 1.0))),
    Profile("1015", "Noida - New Audience", "act_1001", "102", 1000, 260, 260, 0.014, 0.014, 1.2, 1.2,
            learning=True, age_days=2, regions=(("Uttar Pradesh", 1.0, 1.0, 1.0),)),
    # BrightPath Education
    Profile("2011", "Delhi - Lookalike", "act_1002", "201", 3000, 150, 160, 0.021, 0.020, 1.7, 1.6, 0.50, 0.08),
    Profile("2012", "Pune - Interests", "act_1002", "201", 2000, 330, 200, 0.013, 0.016, 2.1, 1.9, 0.30, 0.25,
            ad_mix=((0.6, 0.35, 0.45, 1.1), (0.4, 0.65, 0.55, 0.85)),  # ad 1 drives the CPL rise
            regions=(("Maharashtra", 1.0, 1.0, 1.0),)),
    # Healthy overall, but one of its three regions wastes a quarter of the spend (the location agent's case).
    Profile("2013", "Mumbai - Broad", "act_1002", "201", 1500, 240, 235, 0.015, 0.015, 1.9, 1.8, 0.35, 0.15,
            regions=(("Maharashtra", 0.45, 0.55, 1.0), ("Gujarat", 0.30, 0.36, 1.0), ("Karnataka", 0.25, 0.09, 2.5))),
    # CarePlus Clinics
    Profile("3011", "Jaipur - Clinic Visit", "act_1003", "301", 1000, 280, 290, 0.014, 0.014, 1.8, 1.8, 0.40, 0.12,
            regions=(("Rajasthan", 1.0, 1.0, 1.0),)),
    Profile("3012", "Jaipur - Test Creative", "act_1003", "301", 100, 300, 300, 0.012, 0.012, 1.3, 1.3,
            age_days=7, regions=(("Rajasthan", 1.0, 1.0, 1.0),)),
    Profile("3013", "Old Offer", "act_1003", "301", 500, 400, 400, 0.010, 0.010, 2.0, 2.0, status="PAUSED",
            regions=(("Rajasthan", 1.0, 1.0, 1.0),)),
]


class FakeWorld:
    """Shared simulated Meta state for one process."""

    def __init__(self, seed: int = 42, today: date | None = None):
        self.lock = threading.RLock()
        self.rng = random.Random(seed)
        self.today = today or date.today()
        self.adsets: dict[str, dict] = {}
        self.ads: dict[str, dict] = {}
        self.daily: dict[tuple[str, date], dict] = {}  # (adset_id, day) -> metrics
        self.leads: dict[str, dict] = {}
        self._lead_seq = 900000
        # failure injection for tests: "timeout_applied" | "timeout_not_applied" | "error"
        self.fail_next_update: str | None = None
        self.update_calls: list[tuple[str, dict]] = []
        self._build()

    # ------------------------------------------------------------ world generation
    def _build(self) -> None:
        for p in PROFILES:
            created = datetime.combine(self.today - timedelta(days=p.age_days), time(9), tzinfo=timezone.utc)
            self.adsets[p.adset_id] = {
                "id": p.adset_id,
                "name": p.name,
                "campaign_id": p.campaign,
                "account_id": p.account,
                "status": p.status,
                "effective_status": p.status,
                "daily_budget": str(p.budget_rs * 100),
                "optimization_goal": "LEAD_GENERATION",
                "targeting": {"geo_locations": {"regions": [{"key": REGION_KEYS[r[0]], "name": r[0], "country": "IN"}
                                                            for r in p.regions],
                                                "location_types": ["home", "recent"]},
                              "age_min": 25, "age_max": 55},
                "learning_stage_info": {"status": "LEARNING" if p.learning else "SUCCESS"},
                "created_time": created.isoformat(),
                "updated_time": created.isoformat(),
            }
            for n in (1, 2):
                ad_id = f"{p.adset_id}{n}"
                self.ads[ad_id] = {
                    "id": ad_id,
                    "name": f"{p.name} - Ad {n}",
                    "adset_id": p.adset_id,
                    "campaign_id": p.campaign,
                    "account_id": p.account,
                    "status": p.status,
                    "effective_status": p.status,
                    "creative": {"id": f"cr{ad_id}"},
                }
            if p.status != "ACTIVE":
                continue
            for age in range(1, min(p.age_days, 30) + 1):
                day = self.today - timedelta(days=age)
                recent = age <= 7
                spend = p.budget_rs * self.rng.uniform(0.85, 1.0)
                impressions = int(spend / CPM_RS * 1000)
                ctr = p.ctr if recent else p.ctr_prev
                clicks = int(impressions * ctr * self.rng.uniform(0.9, 1.1))
                cpl = p.cpl if recent else p.cpl_prev
                mu = spend / cpl
                leads = 0 if (recent and p.zero_leads_recent) else max(0, round(self.rng.gauss(mu, math.sqrt(mu))))
                freq = (p.freq if recent else p.freq_prev) * self.rng.uniform(0.95, 1.05)
                self.daily[(p.adset_id, day)] = {
                    "spend": round(spend, 2),
                    "impressions": impressions,
                    "reach": int(impressions / max(freq, 1.0)),
                    "clicks": clicks,
                    "leads": leads,
                    "frequency": round(freq, 3),
                }

    def profile(self, adset_id: str) -> Profile:
        return next(p for p in PROFILES if p.adset_id == adset_id)

    def new_lead(self, ad_id: str, field_data: list[dict], created_time: datetime) -> str:
        with self.lock:
            ad = self.ads[ad_id]
            self._lead_seq += 1
            lead_id = str(self._lead_seq)
            self.leads[lead_id] = {
                "id": lead_id,
                "created_time": created_time.isoformat(),
                "ad_id": ad_id,
                "adset_id": ad["adset_id"],
                "campaign_id": ad["campaign_id"],
                "form_id": f"form{ad['campaign_id']}",
                "field_data": field_data,
                "is_organic": False,
            }
            return lead_id


def apportion(total: int, shares: list[float]) -> list[int]:
    """Split a whole number by shares so the parts add up exactly (largest remainder)."""
    raw = [total * s for s in shares]
    parts = [math.floor(x) for x in raw]
    for i in sorted(range(len(raw)), key=lambda i: raw[i] - parts[i], reverse=True)[: total - sum(parts)]:
        parts[i] += 1
    return parts


_world: FakeWorld | None = None
_world_lock = threading.Lock()


def get_fake_world() -> FakeWorld:
    global _world
    with _world_lock:
        if _world is None:
            _world = FakeWorld()
        return _world


def reset_fake_world(**kwargs) -> FakeWorld:
    global _world
    with _world_lock:
        _world = FakeWorld(**kwargs)
        return _world


class FakeMetaClient:
    """Implements app.meta.base.MetaClient against the FakeWorld."""

    def __init__(self, access_token: str, world: FakeWorld | None = None):
        self.token = access_token
        self.world = world or get_fake_world()

    def _check_token(self) -> None:
        if self.token == EXPIRED_TOKEN or not self.token.startswith(VALID_TOKEN_PREFIX):
            raise MetaAuthError("Error validating access token: Session has expired", code=190)

    # identity
    def get_me(self) -> dict:
        self._check_token()
        return {"id": "61550000000001", "name": "AgencyPilot System User (fake)"}

    def get_permissions(self) -> list[str]:
        self._check_token()
        return ["ads_read", "ads_management", "leads_retrieval", "pages_show_list",
                "pages_read_engagement", "pages_manage_metadata", "business_management"]

    # read
    def get_ad_accounts(self) -> list[dict]:
        self._check_token()
        return copy.deepcopy(ACCOUNTS)

    def get_campaigns(self, account_id: str) -> list[dict]:
        self._check_token()
        return [
            {"id": c["id"], "name": c["name"], "objective": "OUTCOME_LEADS",
             "status": "ACTIVE", "effective_status": "ACTIVE"}
            for c in CAMPAIGNS if c["account"] == account_id
        ]

    def get_adsets(self, account_id: str) -> list[dict]:
        self._check_token()
        with self.world.lock:
            return [copy.deepcopy(a) for a in self.world.adsets.values() if a["account_id"] == account_id]

    def get_ads(self, account_id: str) -> list[dict]:
        self._check_token()
        with self.world.lock:
            return [copy.deepcopy(a) for a in self.world.ads.values() if a["account_id"] == account_id]

    def get_insights(self, account_id: str, level: str, since: date, until: date) -> list[dict]:
        self._check_token()
        rows: list[dict] = []
        with self.world.lock:
            for (adset_id, day), m in sorted(self.world.daily.items(), key=lambda kv: (kv[0][1], kv[0][0])):
                adset = self.world.adsets[adset_id]
                if adset["account_id"] != account_id or not (since <= day <= until):
                    continue
                if level == "adset":
                    rows.append(self._row(adset, None, day, m, (1.0, 1.0, 1.0, 1.0)))
                    continue
                recent = (self.world.today - day).days <= 7
                mix = self.world.profile(adset_id).ad_mix if recent else DEFAULT_AD_MIX
                for n, share in enumerate(mix, 1):
                    rows.append(self._row(adset, f"{adset_id}{n}", day, m, share))
        return rows

    def get_geo_insights(self, account_id: str, since: date, until: date) -> list[dict]:
        """Same daily numbers split by region; leads are split exactly so regions add up to the ad set."""
        self._check_token()
        rows: list[dict] = []
        with self.world.lock:
            for (adset_id, day), m in sorted(self.world.daily.items(), key=lambda kv: (kv[0][1], kv[0][0])):
                adset = self.world.adsets[adset_id]
                if adset["account_id"] != account_id or not (since <= day <= until):
                    continue
                regions = self.world.profile(adset_id).regions
                leads = apportion(m["leads"], [r[2] for r in regions])
                for (name, spend_s, _, _), n_leads in zip(regions, leads):
                    impressions = int(m["impressions"] * spend_s)
                    rows.append({
                        "adset_id": adset["id"], "region": name,
                        "spend": f"{m['spend'] * spend_s:.2f}", "impressions": str(impressions),
                        "reach": str(int(impressions / max(m["frequency"], 1.0))),
                        "clicks": str(int(m["clicks"] * spend_s)),
                        "actions": [{"action_type": "onsite_conversion.lead_grouped", "value": str(n_leads)}],
                        "date_start": day.isoformat(), "date_stop": day.isoformat(),
                    })
        return rows

    @staticmethod
    def _row(adset: dict, ad_id: str | None, day: date, m: dict, share: tuple) -> dict:
        spend_s, leads_s, clicks_s, freq_f = share
        impressions = int(m["impressions"] * spend_s)
        freq = round(m["frequency"] * freq_f, 3)
        row = {
            "campaign_id": adset["campaign_id"],
            "adset_id": adset["id"],
            "spend": f"{m['spend'] * spend_s:.2f}",
            "impressions": str(impressions),
            "reach": str(int(impressions / max(freq, 1.0))),
            "clicks": str(int(m["clicks"] * clicks_s)),
            "frequency": str(freq),
            "actions": [{"action_type": "onsite_conversion.lead_grouped", "value": str(round(m["leads"] * leads_s))}],
            "date_start": day.isoformat(),
            "date_stop": day.isoformat(),
        }
        if ad_id:
            row["ad_id"] = ad_id
        return row

    def get_adset(self, adset_id: str) -> dict:
        self._check_token()
        with self.world.lock:
            if adset_id not in self.world.adsets:
                raise MetaNotFoundError(f"Ad set {adset_id} not found", code=100)
            return copy.deepcopy(self.world.adsets[adset_id])

    def get_lead(self, lead_id: str) -> dict:
        self._check_token()
        with self.world.lock:
            if lead_id not in self.world.leads:
                raise MetaNotFoundError(f"Lead {lead_id} not found", code=100)
            return copy.deepcopy(self.world.leads[lead_id])

    # write
    def update_adset(self, adset_id: str, *, status: str | None = None, daily_budget: int | None = None) -> dict:
        self._check_token()
        with self.world.lock:
            if adset_id not in self.world.adsets:
                raise MetaNotFoundError(f"Ad set {adset_id} not found", code=100)
            self.world.update_calls.append((adset_id, {"status": status, "daily_budget": daily_budget}))
            failure, self.world.fail_next_update = self.world.fail_next_update, None
            if failure == "error":
                raise MetaError("(#100) Invalid parameter", code=100)
            if failure == "timeout_not_applied":
                raise MetaTimeoutError("Simulated timeout (change NOT applied)")
            adset = self.world.adsets[adset_id]
            if status is not None:
                adset["status"] = status
                adset["effective_status"] = status
            if daily_budget is not None:
                adset["daily_budget"] = str(int(daily_budget))
            adset["updated_time"] = datetime.now(timezone.utc).isoformat()
            if failure == "timeout_applied":
                raise MetaTimeoutError("Simulated timeout (change WAS applied)")
            return {"success": True}
