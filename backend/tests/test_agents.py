"""Monitor / optimizer decisions and reporting, on the simulated accounts."""
import uuid

from sqlalchemy import select

from app.agents.monitor import wilson_lower
from app.meta.base import leads_from_actions
from app.models import Recommendation


def run(api, agency, acct: str) -> dict:
    cid = agency["clients"][acct]["id"]
    return api.post(f"/api/v1/agents/run/{cid}", json={"sync": False, "report": True},
                    headers=agency["headers"]).json()


def recs_by_adset(db, agency, acct: str) -> dict[str, list[Recommendation]]:
    from app.models import AdSet

    cid = uuid.UUID(agency["clients"][acct]["id"])
    out: dict[str, list] = {}
    for rec, meta_id in db.execute(select(Recommendation, AdSet.meta_adset_id)
                                   .join(AdSet, AdSet.id == Recommendation.adset_id)
                                   .where(Recommendation.client_id == cid)).all():
        out.setdefault(meta_id, []).append(rec)
    return out


def test_sunrise_decisions(api, agency, db):
    out = run(api, agency, "act_1001")
    codes = {f["adset"]: {x["code"] for x in f["findings"]} for f in out["optimize"]["findings"]}
    assert "learning" in codes["Noida - New Audience"]
    assert "spend_no_leads" in codes["Noida - Image"]
    assert "creative_fatigue" in codes["Gurgaon - Video 1"]
    recs = recs_by_adset(db, agency, "act_1001")
    # zero-lead ad set -> pause
    assert [r.action_type for r in recs["1014"]] == ["pause_adset"]
    # learning ad set -> never touched
    assert "1015" not in recs
    # fatigued ad set -> creative advice, NOT a budget cut
    assert {r.action_type for r in recs["1012"]} == {"advice"}
    # efficient ad set -> +10% budget, rounded, within limits
    inc = [r for r in recs["1011"] if r.action_type == "update_budget"]
    assert inc and inc[0].params["daily_budget"] == 220000


def test_cpl_spike_cut_and_efficient_scale(api, agency, db):
    run(api, agency, "act_1002")
    recs = recs_by_adset(db, agency, "act_1002")
    cut = [r for r in recs["2012"] if r.action_type == "update_budget"][0]
    assert cut.params["daily_budget"] == 160000  # -20%
    assert "cpl_spike" in cut.finding_codes
    inc = [r for r in recs["2011"] if r.action_type == "update_budget"][0]
    assert inc.params["daily_budget"] == 330000
    # Steady ad set overall: no pause or budget change, only its weak region is pointed out.
    assert [(r.action_type, r.params.get("location")) for r in recs["2013"]] == [("advice", "Karnataka")]


def test_insufficient_data_and_paused_get_no_action(api, agency, db):
    out = run(api, agency, "act_1003")
    codes = {f["adset"]: {x["code"] for x in f["findings"]} for f in out["optimize"]["findings"]}
    assert codes.get("Jaipur - Test Creative") == {"insufficient_data"}
    recs = recs_by_adset(db, agency, "act_1003")
    assert "3012" not in recs and "3013" not in recs


def test_rerun_does_not_duplicate(api, agency, db):
    run(api, agency, "act_1001")
    first = sum(len(v) for v in recs_by_adset(db, agency, "act_1001").values())
    run(api, agency, "act_1001")
    assert sum(len(v) for v in recs_by_adset(db, agency, "act_1001").values()) == first


def test_quota_limits_number_of_recommendations(api, agency, db):
    cid = agency["clients"]["act_1001"]["id"]
    pol = api.get(f"/api/v1/clients/{cid}/policy", headers=agency["headers"]).json()["policy"]
    pol["budget"]["max_actions_per_day"] = 1
    api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"]).raise_for_status()
    run(api, agency, "act_1001")
    pending = [r for v in recs_by_adset(db, agency, "act_1001").values() for r in v if r.status == "pending"]
    assert len(pending) == 1


def test_automation_disabled(api, agency, db):
    cid = agency["clients"]["act_1001"]["id"]
    pol = api.get(f"/api/v1/clients/{cid}/policy", headers=agency["headers"]).json()["policy"]
    pol["safety"]["automation_enabled"] = False
    api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"]).raise_for_status()
    out = run(api, agency, "act_1001")
    assert out["optimize"]["skipped"] and recs_by_adset(db, agency, "act_1001") == {}


def test_daily_report_uses_template_without_ai(api, agency):
    out = run(api, agency, "act_1001")
    assert out["report"]["generated_by"] == "template"
    assert "Needs your approval" in out["report"]["text"]


def test_dashboard(api, agency):
    rows = api.get("/api/v1/dashboard", headers=agency["headers"]).json()["clients"]
    assert len(rows) == 3 and all(r["last_7_days"]["spend"] > 0 for r in rows)


def test_wilson_lower_bound():
    assert wilson_lower(5, 10) < 0.30  # small sample: not confident
    assert wilson_lower(8, 9) > 0.50
    assert wilson_lower(0, 0) == 0.0


def test_leads_from_actions():
    assert leads_from_actions([{"action_type": "lead", "value": "4"}]) == 4
    assert leads_from_actions([{"action_type": "onsite_conversion.lead_grouped", "value": "3"},
                               {"action_type": "lead", "value": "5"}]) == 3
    assert leads_from_actions(None) == 0
