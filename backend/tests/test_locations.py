"""Location data: region sync, the location rule, suggestions, the API and the Investigator's location tool.

No test calls a real AI provider: the Investigator runs with the scripted FakeAI.
"""
import json
import math
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.agents.investigator import investigate_adset
from app.agents.lead_capture import backfill_lead_cities
from app.agents.lead_quality import normalize_city
from app.agents.locations import LocationStats, assess_locations, poisson_cdf
from app.agents.optimizer import run_monitor_and_optimize
from app.core.crypto import encrypt_json
from app.meta.base import MetaAuthError, MetaError
from app.meta.fake import FakeMetaClient
from app.models import AdAccount, AgentRun, DailyInsight, GeoInsight, Lead, MetaConnection, Recommendation
from app.policy.schema import ClientPolicyModel
from tests.conftest import get_adset, make_agency
from tests.test_investigator import FakeAI, ctx, diagnosis


def set_policy(api, agency, acct: str, **sections) -> None:
    cid = agency["clients"][acct]["id"]
    pol = api.get(f"/api/v1/clients/{cid}/policy", headers=agency["headers"]).json()["policy"]
    for section, values in sections.items():
        pol[section].update(values)
    api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"]).raise_for_status()


def tool_output(req: dict) -> dict:
    return json.loads(next(i["output"] for i in req["input"] if i.get("type") == "function_call_output"))


# ---------------------------------------------------------------- sync
def test_region_numbers_add_up_to_each_adset(agency, db):
    adset = get_adset(db, "2013")
    geo = db.execute(select(GeoInsight.date, func.sum(GeoInsight.spend), func.sum(GeoInsight.leads),
                            func.count(GeoInsight.id))
                     .where(GeoInsight.adset_id == adset.id).group_by(GeoInsight.date)).all()
    daily = {r.date: r for r in db.scalars(select(DailyInsight).where(
        DailyInsight.adset_id == adset.id, DailyInsight.level == "adset"))}
    assert len(geo) == len(daily) > 20
    for day, spend, leads, regions in geo:
        assert regions == 3  # Maharashtra, Gujarat, Karnataka
        assert leads == daily[day].leads  # leads split exactly
        assert math.isclose(float(spend), float(daily[day].spend), abs_tol=0.05)
    # Paused ad sets have no delivery, so no region rows either.
    assert db.scalar(select(func.count(GeoInsight.id)).where(
        GeoInsight.adset_id == get_adset(db, "3013").id)) == 0


def test_resync_replaces_region_rows_instead_of_adding(api, agency, db):
    before = db.scalar(select(func.count(GeoInsight.id)))
    api.post("/api/v1/meta/sync", json={"wait": True}, headers=agency["headers"]).raise_for_status()
    assert db.scalar(select(func.count(GeoInsight.id))) == before


def test_region_sync_failure_does_not_fail_the_sync(api, agency, db, monkeypatch):
    def boom(self, *a, **k):
        raise MetaError("(#100) breakdown not supported")

    monkeypatch.setattr(FakeMetaClient, "get_geo_insights", boom)
    out = api.post("/api/v1/meta/sync", json={"wait": True}, headers=agency["headers"]).json()["results"]
    assert all(r["status"] == "completed" and r["geo_insight_rows"] is None for r in out)
    assert db.scalar(select(func.count(GeoInsight.id))) > 0  # earlier rows kept


def test_region_sync_auth_error_still_marks_connection_invalid(api, agency, db, monkeypatch):
    def expired(self, *a, **k):
        raise MetaAuthError("Session has expired", code=190)

    monkeypatch.setattr(FakeMetaClient, "get_geo_insights", expired)
    out = api.post("/api/v1/meta/sync", json={"wait": True}, headers=agency["headers"]).json()["results"]
    assert all(r["status"] == "failed" for r in out)
    assert db.scalar(select(MetaConnection.status)) == "invalid"


# ---------------------------------------------------------------- the rule
def test_poisson_cdf():
    assert math.isclose(poisson_cdf(0, 3.0), math.exp(-3))
    assert math.isclose(poisson_cdf(1, 2.0), 3 * math.exp(-2))
    assert poisson_cdf(5, 0) == 1.0 and poisson_cdf(-1, 4) == 0.0
    assert poisson_cdf(800, 900.0) < 0.01  # large numbers do not underflow
    assert poisson_cdf(4, 12.3) < 0.01 < poisson_cdf(8, 12.3)


def _locs(*rows) -> list[LocationStats]:
    return [LocationStats(location=n, spend=s, leads=leads) for n, s, leads in rows]


WEAK = (("Maharashtra", 4400, 22), ("Gujarat", 2900, 14), ("Karnataka", 2400, 3))


def test_weak_location_is_flagged_with_the_numbers_behind_it():
    a = assess_locations(_locs(*WEAK), 39, ClientPolicyModel())
    assert [x.location for x in a.flagged] == ["Karnataka"]
    k = a.flagged[0]
    assert math.isclose(k.rest_cpl, 7300 / 36)
    assert math.isclose(k.expected_leads, 2400 / (7300 / 36))
    assert k.p_value < 0.05 and k.wasted_spend > 1500
    assert not any(x.significantly_worse for x in a.locations if x.location != "Karnataka")


@pytest.mark.parametrize("change, why", [
    ({"locations": {"protected_locations": [" karnataka "]}}, "protected"),
    ({"locations": {"min_spend_per_location": 5000}}, "too little spend there"),
    ({"locations": {"enabled": False}}, "location checks off"),
    ({"performance": {"target_cpl": 1000, "max_cpl": 1500}}, "still under the target CPL"),
])
def test_location_is_not_flagged_when(change, why):
    policy = ClientPolicyModel.model_validate({k: v for k, v in change.items()})
    a = assess_locations(_locs(*WEAK), 39, policy)
    assert a.flagged == [], why


def test_location_is_not_flagged_on_thin_or_partial_data():
    policy = ClientPolicyModel()
    # Region rows cover only 39 of 80 leads (Meta did not break leads down): no CPL judgement.
    partial = assess_locations(_locs(*WEAK), 80, policy)
    assert partial.flagged == [] and not partial.complete and "cover" in partial.note
    # One location only: nothing to compare with.
    assert assess_locations(_locs(("Delhi", 9000, 10)), 10, policy).flagged == []
    # "Unknown" can't be excluded.
    assert assess_locations(_locs(("Maharashtra", 4400, 22), ("Unknown", 2400, 0)), 22, policy).flagged == []
    # A small gap that could be luck (5 leads where about 7 were expected).
    assert assess_locations(_locs(("Maharashtra", 7300, 36), ("Karnataka", 1500, 5)), 41, policy).flagged == []


def test_policy_rejects_a_ratio_that_would_flag_almost_everything(api, agency):
    cid = agency["clients"]["act_1002"]["id"]
    pol = api.get(f"/api/v1/clients/{cid}/policy", headers=agency["headers"]).json()["policy"]
    assert pol["locations"]["cpl_ratio_to_flag"] == 1.8  # older saved policies get the defaults
    pol["locations"]["cpl_ratio_to_flag"] = 1.0
    assert api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"]).status_code == 422


# ---------------------------------------------------------------- monitor + optimizer
def test_only_the_weak_region_is_flagged_across_all_clients(agency, db):
    flagged = []
    for acct in ("act_1001", "act_1002", "act_1003"):
        out = run_monitor_and_optimize(db, agency["agency_id"], uuid.UUID(agency["clients"][acct]["id"]))
        flagged += [(e["adset"], x["title"]) for e in out["findings"] for x in e["findings"]
                    if x["code"] == "location_underperforming"]
    assert len(flagged) == 1 and flagged[0][0] == "Mumbai - Broad" and "Karnataka" in flagged[0][1]


def test_location_suggestion_is_advice_with_numbers_and_never_duplicated(api, agency, db):
    cid = uuid.UUID(agency["clients"]["act_1002"]["id"])
    for _ in range(2):
        run_monitor_and_optimize(db, agency["agency_id"], cid)
    adset = get_adset(db, "2013")
    recs = db.scalars(select(Recommendation).where(Recommendation.adset_id == adset.id)).all()
    assert len(recs) == 1
    rec = recs[0]
    assert rec.action_type == "advice" and rec.status == "info"  # the gateway can't edit targeting
    assert rec.title == "Exclude Karnataka from 'Mumbai - Broad'"
    assert rec.params == {"topic": "exclude_location:karnataka", "location": "Karnataka", "dimension": "region"}
    assert rec.evidence["metrics"]["location"] == "Karnataka" and rec.expected_daily_impact > 0
    assert "Ads Manager" in rec.reason


def test_a_location_suggestion_does_not_hide_other_advice_on_the_same_adset(api, agency, db):
    # Before, only one piece of advice per ad set could wait at a time.
    from app.agents.optimizer import _advice, advice_key, open_advice

    cid = uuid.UUID(agency["clients"]["act_1002"]["id"])
    run_monitor_and_optimize(db, agency["agency_id"], cid)
    adset = get_adset(db, "2013")
    assert open_advice(db, adset.id, "refresh_creative") is None
    assert open_advice(db, adset.id, "exclude_location:karnataka") is not None
    assert advice_key(cid, adset.id, "a", date(2026, 1, 1)) != advice_key(cid, adset.id, "b", date(2026, 1, 1))
    assert _advice(None, set(), {}, "r", "t")["params"] == {"topic": "check"}


def test_protected_location_gets_no_suggestion(api, agency, db):
    set_policy(api, agency, "act_1002", locations={"protected_locations": ["Karnataka"]})
    run_monitor_and_optimize(db, agency["agency_id"], uuid.UUID(agency["clients"]["act_1002"]["id"]))
    assert db.scalar(select(func.count(Recommendation.id)).where(
        Recommendation.adset_id == get_adset(db, "2013").id)) == 0


# ---------------------------------------------------------------- lead-form cities
@pytest.mark.parametrize("raw, city", [
    ("  gurugram,", "Gurgaon"), ("BENGALURU", "Bangalore"), ("new   delhi", "Delhi"), ("pune", "Pune"),
    ("", ""), (None, ""), ("x" * 300, "X" + "x" * 99),
])
def test_city_normalisation(raw, city):
    assert normalize_city(raw) == city


def _lead(db, acct: AdAccount, adset_id, city_answer: str | None, status: str = "new", *, city=None) -> Lead:
    fields = [{"name": "full_name", "values": ["A B"]}]
    if city_answer is not None:
        fields.append({"name": "city", "values": [city_answer]})
    lead = Lead(agency_id=acct.agency_id, client_id=acct.client_id, ad_account_id=acct.id, adset_id=adset_id,
                meta_lead_id=str(uuid.uuid4()), field_data_ciphertext=encrypt_json(fields), city=city,
                status=status, created_time=datetime.now(timezone.utc) - timedelta(days=2))
    db.add(lead)
    db.commit()
    return lead


def test_backfill_fills_city_for_older_leads_once(agency, db):
    adset = get_adset(db, "2013")
    acct = db.get(AdAccount, adset.ad_account_id)
    a = _lead(db, acct, adset.id, "bengaluru")
    b = _lead(db, acct, adset.id, None)
    assert backfill_lead_cities(db) == 2
    db.refresh(a)
    db.refresh(b)
    assert (a.city, b.city) == ("Bangalore", "")  # "" = no answer, so it is not retried
    assert backfill_lead_cities(db) == 0


def test_performance_api_shows_locations_and_lead_cities_per_agency(api, agency, db):
    adset = get_adset(db, "2013")
    acct = db.get(AdAccount, adset.ad_account_id)
    for status in ("junk", "junk", "qualified", "new"):
        _lead(db, acct, adset.id, "x", status, city="Bangalore")
    _lead(db, acct, adset.id, "x", "qualified", city="Mumbai")
    cid = agency["clients"]["act_1002"]["id"]
    perf = api.get(f"/api/v1/clients/{cid}/performance", headers=agency["headers"]).json()

    locs = {x["location"]: x for x in perf["locations"]}
    assert set(locs) == {"Delhi", "Maharashtra", "Gujarat", "Karnataka"}
    assert locs["Karnataka"]["flagged_in"] == ["Mumbai - Broad"] and locs["Gujarat"]["flagged_in"] == []
    assert math.isclose(sum(x["share_of_spend"] for x in perf["locations"]), 1.0, abs_tol=0.001)
    mumbai = next(a for a in perf["adsets"] if a["name"] == "Mumbai - Broad")
    assert [x["location"] for x in mumbai["locations"] if x["flagged"]] == ["Karnataka"]
    assert any(f["code"] == "location_underperforming" for f in mumbai["findings"])
    cities = {c["city"]: c for c in perf["lead_cities"]}
    assert cities["Bangalore"] == {"city": "Bangalore", "leads": 4, "reviewed": 3, "qualified": 1, "junk": 2,
                                   "suspected_junk": 0, "junk_rate": 0.6667, "qualify_rate": 0.3333}
    # Another agency can't read this client at all.
    _, other = make_agency("Other Agency", "other@test.com")
    assert api.get(f"/api/v1/clients/{cid}/performance", headers=other).status_code == 404


# ---------------------------------------------------------------- Investigator
def test_investigator_finds_the_region_and_proposes_excluding_it(api, agency, db):
    client_id, adset, codes = ctx(db, agency, "act_1002", "2013")
    code, seen = codes.code(adset.id), {}

    def script(n, req):
        if n == 1:
            return [("get_location_breakdown", {"adset": code}), ("get_location_breakdown", {"adset": None})]
        outputs = [json.loads(i["output"]) for i in req["input"] if i.get("type") == "function_call_output"]
        seen["adset"], seen["client"] = outputs[0], outputs[1]
        return [("submit_diagnosis", diagnosis(root_cause="location_mismatch", recommended_action="exclude_location",
                                               target=code, location="karnataka"))]

    fake = FakeAI(script)
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)

    regions = {r["location"]: r for r in seen["adset"]["regions"]}
    assert regions["Karnataka"]["clearly_worse_than_rest"] is True
    assert regions["Maharashtra"]["clearly_worse_than_rest"] is False
    assert regions["Karnataka"]["previous_window"]["spend"] > 0
    assert seen["adset"]["targeting"]["targeted"] == ["Maharashtra", "Gujarat", "Karnataka"]
    assert seen["adset"]["region_leads_cover_pct"] == 100
    by_adset = {r["location"]: r["by_adset"] for r in seen["client"]["regions"]}
    assert [a["adset"] for a in by_adset["Karnataka"]] == [code]
    assert "location_underperforming" in inv.trigger_codes  # the rule's finding started it
    # Ad set and client names stay hidden from the AI; region names are needed to reason about them.
    sent = json.dumps([r["input"] for r in fake.requests])
    assert "Mumbai - Broad" not in sent and "BrightPath" not in sent and "Karnataka" in sent

    rec = db.get(Recommendation, inv.recommendation_id)
    assert inv.root_cause == "location_mismatch" and inv.action_params["location"] == "karnataka"
    assert rec.action_type == "advice" and rec.status == "info" and rec.investigation_id == inv.id
    assert rec.title == "Exclude Karnataka from 'Mumbai - Broad'"
    assert rec.params["location"] == "Karnataka" and rec.evidence["location"]["flagged"] is True


def test_investigator_attaches_to_the_rules_location_suggestion(api, agency, db):
    client_id, adset, codes = ctx(db, agency, "act_1002", "2013")
    run_monitor_and_optimize(db, agency["agency_id"], client_id)
    existing = db.scalar(select(Recommendation).where(Recommendation.adset_id == adset.id))
    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(
        root_cause="location_mismatch", recommended_action="exclude_location", location="Karnataka"))])
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    assert inv.recommendation_id == existing.id
    assert db.scalar(select(func.count(Recommendation.id)).where(Recommendation.adset_id == adset.id)) == 1
    recs = api.get(f"/api/v1/recommendations?client_id={client_id}&status=info", headers=agency["headers"]).json()
    shown = next(r for r in recs if r["id"] == str(existing.id))
    assert shown["ai_diagnosis"]["agrees"] is True


@pytest.mark.parametrize("location, protected, outcome", [
    ("Karnataka", ["Karnataka"], "protected locations"),
    ("Kerala", [], "no delivery numbers"),
])
def test_investigator_location_proposals_are_checked_by_code(api, agency, db, location, protected, outcome):
    set_policy(api, agency, "act_1002", locations={"protected_locations": protected})
    client_id, adset, codes = ctx(db, agency, "act_1002", "2013")
    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(
        root_cause="location_mismatch", recommended_action="exclude_location", location=location))])
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    assert inv.status == "completed" and inv.recommendation_id is None and outcome in inv.outcome
    assert db.scalar(select(func.count(Recommendation.id)).where(Recommendation.adset_id == adset.id)) == 0


def test_location_tool_on_an_adset_without_region_rows(agency, db):
    client_id, adset, codes = ctx(db, agency, "act_1003", "3013")  # paused: no delivery
    fake = FakeAI(lambda n, req: [("get_location_breakdown", {"adset": codes.code(adset.id)})] if n == 1
                  else [("submit_diagnosis", diagnosis(recommended_action="no_action"))])
    investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    out = tool_output(fake.requests[1])
    assert out["regions"] == [] and "No region numbers" in out["note"]
    assert db.scalar(select(func.count(AgentRun.id)).where(AgentRun.agent == "investigator")) == 1
