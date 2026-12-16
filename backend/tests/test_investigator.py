"""Investigator agent, with a scripted stand-in for OpenAI. No test calls a real AI provider."""
import json
import uuid
from types import SimpleNamespace

import httpx
import openai
import pytest
from sqlalchemy import func, select

from app.agents.investigator import (
    EntityCodes,
    InvestigatorUnavailable,
    Toolbox,
    auto_investigate,
    investigate_adset,
)
from app.agents.optimizer import run_monitor_and_optimize
from app.core.config import get_settings
from app.models import AdSet, AuditLog, DailyInsight, Investigation, Recommendation
from app.policy.service import get_active_policy
from tests.conftest import add_member, get_adset, make_agency


# ---------------------------------------------------------------- scripted fake OpenAI client
class _Call:
    type = "function_call"

    def __init__(self, name: str, args: dict, n: int):
        self.name, self.arguments, self.call_id = name, json.dumps(args), f"call_{n}"

    def model_dump(self, **_):
        return {"type": "function_call", "name": self.name, "arguments": self.arguments, "call_id": self.call_id}


class _Reasoning:
    type = "reasoning"

    def model_dump(self, **_):
        return {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "opaque"}


class FakeAI:
    """`script(round_no, request)` returns the tool calls for that round: [(name, args), ...]."""

    def __init__(self, script, fail: Exception | None = None):
        self.script, self.fail, self.requests = script, fail, []
        self.responses = self

    def create(self, **kwargs):
        self.requests.append(json.loads(json.dumps(kwargs, default=str)))
        if self.fail:
            raise self.fail
        calls = self.script(len(self.requests), kwargs)
        return SimpleNamespace(
            status="completed", incomplete_details=None,
            usage=SimpleNamespace(input_tokens=1000, output_tokens=150,
                                  input_tokens_details=SimpleNamespace(cached_tokens=400)),
            output=[_Reasoning()] + [_Call(n, a, i) for i, (n, a) in enumerate(calls)],
        )


def diagnosis(**overrides) -> dict:
    d = {"root_cause": "creative_fatigue", "confidence": "high", "summary": "s", "evidence": ["e1", "e2"],
         "recommended_action": "refresh_creative", "target": None, "budget_change_percent": None,
         "expected_impact": "CPL back to normal", "watch_next": "click rate"}
    d.update(overrides)
    return d


def ctx(db, agency, acct: str, meta_adset_id: str):
    client_id = uuid.UUID(agency["clients"][acct]["id"])
    adset = get_adset(db, meta_adset_id)
    codes = EntityCodes(db, agency["agency_id"], client_id, mask_names=True)
    return client_id, adset, codes


# ---------------------------------------------------------------- tests
def test_ad_level_insights_are_synced_without_changing_adset_totals(agency, db):
    n_ad = db.scalar(select(func.count(DailyInsight.id)).where(DailyInsight.level == "ad"))
    n_adset = db.scalar(select(func.count(DailyInsight.id)).where(DailyInsight.level == "adset"))
    assert n_ad == 2 * n_adset  # two ads per ad set in the simulator


def test_fatigue_investigation_end_to_end(agency, db):
    client_id, adset, codes = ctx(db, agency, "act_1001", "1012")
    code = codes.code(adset.id)
    seen = {}

    def script(n, req):
        if n == 1:
            return [("get_ad_breakdown", {"adset": code}), ("get_daily_trend", {"adset": code, "days": 14})]
        if n == 2:
            seen["breakdown"] = json.loads(next(i["output"] for i in req["input"]
                                                if i.get("type") == "function_call_output"))
            return [("compare_adsets", {})]
        tired = max(seen["breakdown"]["ads"], key=lambda a: a["current_window"]["frequency"])
        return [("submit_diagnosis", diagnosis(
            summary=f"{tired['code']} in {code} is worn out.", evidence=[f"{tired['code']} frequency high"],
            recommended_action="pause_ad", target=tired["code"]))]

    fake = FakeAI(script)
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)

    assert inv.status == "completed" and inv.root_cause == "creative_fatigue"
    events = db.scalars(select(AuditLog.event_type).where(AuditLog.resource_id == str(inv.id))).all()
    assert set(events) == {"investigation.started", "investigation.completed"}
    assert inv.llm_calls == 3 and inv.tool_calls == 3
    assert inv.input_tokens == 3000 and inv.cached_input_tokens == 1200 and inv.output_tokens == 450
    assert [s["tool"] for s in inv.steps] == ["get_ad_breakdown", "get_daily_trend", "compare_adsets",
                                              "submit_diagnosis"]
    # The simulator wears out ad 1 of this ad set; the per-ad numbers must show it.
    ads = {a["code"]: a for a in seen["breakdown"]["ads"]}
    tired = max(ads.values(), key=lambda a: a["current_window"]["frequency"])
    assert codes.by_code[tired["code"]].meta_ad_id == "10121"
    assert tired["current_window"]["ctr_pct"] < min(a["current_window"]["ctr_pct"] for a in ads.values()
                                                    if a is not tired)
    # Codes are swapped back to real names for people; the AI never saw real names.
    assert "Gurgaon - Video 1 - Ad 1" in inv.summary
    sent = json.dumps([r["input"] for r in fake.requests] + [r["instructions"] for r in fake.requests])
    assert "Gurgaon" not in sent and "Sunrise" not in sent and "Noida" not in sent
    # Every request is stateless, keeps nothing at OpenAI and passes reasoning back encrypted.
    assert all(r["store"] is False and r["include"] == ["reasoning.encrypted_content"] for r in fake.requests)
    assert fake.requests[0]["tool_choice"] == "required"
    # "Pause one ad" is not something the gateway can do: it becomes advice for a person.
    rec = db.get(Recommendation, inv.recommendation_id)
    assert rec.status == "info" and rec.action_type == "advice" and rec.investigation_id == inv.id
    assert "Gurgaon - Video 1 - Ad 1" in rec.title


def test_pause_proposal_is_a_normal_recommendation_the_gateway_executes(api, agency, db):
    client_id, adset, codes = ctx(db, agency, "act_1001", "1014")
    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(
        root_cause="lead_form_or_offer", recommended_action="pause_adset", target=codes.code(adset.id)))])
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    rec = db.get(Recommendation, inv.recommendation_id)
    assert rec.status == "pending" and rec.action_type == "pause_adset" and rec.investigation_id == inv.id
    assert inv.outcome.startswith("Sent for approval")

    recs = api.get("/api/v1/recommendations?status=pending", headers=agency["headers"]).json()
    shown = next(r for r in recs if r["id"] == str(rec.id))
    assert shown["ai_diagnosis"]["agrees"] is True and shown["ai_diagnosis"]["proposed_by_ai"] is True

    r = api.post(f"/api/v1/recommendations/{rec.id}/approve", headers=agency["headers"]).json()
    assert r["status"] == "succeeded"


def test_budget_cut_is_clamped_to_policy(agency, db):
    client_id, adset, codes = ctx(db, agency, "act_1002", "2012")
    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(
        root_cause="weak_creative", recommended_action="cut_budget", target=codes.code(adset.id),
        budget_change_percent=-80))])
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    rec = db.get(Recommendation, inv.recommendation_id)
    assert rec.action_type == "update_budget"
    assert rec.params["change_percent"] == -20.0  # policy max decrease, not the AI's -80%
    assert rec.params["daily_budget"] == 160000


def test_matching_suggestion_gets_the_diagnosis_instead_of_a_duplicate(agency, db):
    client_id, adset, codes = ctx(db, agency, "act_1001", "1014")
    run_monitor_and_optimize(db, agency["agency_id"], client_id)
    existing = db.scalar(select(Recommendation).where(Recommendation.adset_id == adset.id))
    assert existing.action_type == "pause_adset"
    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(recommended_action="pause_adset"))])
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    assert inv.recommendation_id == existing.id
    db.refresh(existing)
    assert existing.investigation_id == inv.id
    assert db.scalar(select(func.count(Recommendation.id)).where(Recommendation.adset_id == adset.id)) == 1


def test_disagreeing_diagnosis_is_flagged_on_the_existing_suggestion(api, agency, db):
    client_id, adset, codes = ctx(db, agency, "act_1002", "2012")
    run_monitor_and_optimize(db, agency["agency_id"], client_id)  # rules propose a budget cut
    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(recommended_action="refresh_creative"))])
    investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    recs = api.get(f"/api/v1/recommendations?client_id={client_id}&status=pending",
                   headers=agency["headers"]).json()
    cut = next(r for r in recs if r["adset_id"] == str(adset.id) and r["action_type"] == "update_budget")
    assert cut["ai_diagnosis"]["agrees"] is False
    assert cut["ai_diagnosis"]["action_label"] == "Refresh the creative"


def test_step_limit_forces_a_final_answer(agency, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "investigator_max_steps", 3)
    client_id, adset, codes = ctx(db, agency, "act_1001", "1012")
    code = codes.code(adset.id)

    def script(n, req):
        if req["tool_choice"] != "required":
            return [("submit_diagnosis", diagnosis(root_cause="not_enough_data", recommended_action="wait_for_data",
                                                   confidence="low"))]
        return [("get_daily_trend", {"adset": code, "days": 7})]

    fake = FakeAI(script)
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    assert inv.llm_calls == 3
    assert fake.requests[2]["tool_choice"] == {"type": "function", "name": "submit_diagnosis"}
    assert inv.status == "completed" and inv.recommendation_id is None
    assert inv.outcome == "No change suggested."


def test_token_budget_forces_a_final_answer(agency, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "investigator_max_input_tokens", 1500)
    client_id, adset, codes = ctx(db, agency, "act_1001", "1012")
    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(recommended_action="no_action"))]
                  if req["tool_choice"] != "required" else [("compare_adsets", {})])
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    assert inv.llm_calls == 3  # 1000 tokens after call 1, 2000 after call 2 -> call 3 must answer


def test_codes_only_reach_the_investigated_client(agency, db):
    client_id, adset, codes = ctx(db, agency, "act_1003", "3011")
    names = set(codes.name_of.values())
    assert "Jaipur - Clinic Visit" in names and "Gurgaon - Carousel" not in names
    box = Toolbox(db, agency["agency_id"], client_id, adset, get_active_policy(db, agency["agency_id"], client_id),
                  codes, __import__("datetime").date.today())
    assert "error" in box.execute("get_daily_trend", {"adset": "ADSET_99", "days": 7})
    assert "error" in box.execute("get_targeting", {"adset": "AD_01"})  # an ad code is not an ad set
    assert "error" in box.execute("delete_everything", {})
    out = box.execute("compare_adsets", {})
    assert len(out["adsets"]) == 3  # CarePlus has 3 ad sets


def test_ai_failure_marks_failed_and_proposes_nothing(agency, db):
    client_id, adset, _ = ctx(db, agency, "act_1001", "1014")
    fake = FakeAI(None, fail=openai.APIConnectionError(
        request=httpx.Request("POST", "https://api.openai.com/v1/responses")))
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    assert inv.status == "failed" and "Network" in inv.error and inv.recommendation_id is None
    assert db.scalar(select(func.count(Recommendation.id))) == 0


def test_daily_cap(agency, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "investigator_max_per_day", 1)
    client_id, adset, _ = ctx(db, agency, "act_1001", "1014")
    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(recommended_action="no_action"))])
    investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    with pytest.raises(InvestigatorUnavailable) as exc:
        investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    assert exc.value.status_code == 429
    assert len(fake.requests) == 1  # the second run never reached the AI


def test_auto_investigates_problems_once_per_cooldown(agency, db):
    client_id = uuid.UUID(agency["clients"]["act_1001"]["id"])
    summary = run_monitor_and_optimize(db, agency["agency_id"], client_id)
    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(recommended_action="wait_for_data"))])
    first = auto_investigate(db, agency["agency_id"], client_id, summary, client=fake)
    assert len(first["investigated"]) == 2  # per-client limit per cycle
    done = {db.get(Investigation, uuid.UUID(i["investigation_id"])).adset_id for i in first["investigated"]}
    zero_leads = get_adset(db, "1014").id
    assert zero_leads in done  # critical problems first
    second = auto_investigate(db, agency["agency_id"], client_id, summary, client=fake)
    investigated_again = {db.get(Investigation, uuid.UUID(i["investigation_id"])).adset_id
                          for i in second["investigated"]}
    assert not (investigated_again & done)  # cooldown: not the same ad sets again
    assert any(s["why"] == "investigated recently" for s in second["skipped"])


def test_auto_is_off_without_ai(agency, db):
    client_id = uuid.UUID(agency["clients"]["act_1001"]["id"])
    summary = run_monitor_and_optimize(db, agency["agency_id"], client_id)
    out = auto_investigate(db, agency["agency_id"], client_id, summary)  # tests run with LLM_ENABLED=false
    assert "AI is turned off" in out["skipped"]
    assert db.scalar(select(func.count(Investigation.id))) == 0


def test_endpoints_roles_tenancy_and_status(api, agency, db):
    client_id, adset, _ = ctx(db, agency, "act_1001", "1014")
    url = f"/api/v1/clients/{client_id}/adsets/{adset.id}/investigate"
    analyst = add_member(api, agency["headers"], "analyst@test.com", "analyst")
    assert api.post(url, headers=analyst).status_code == 403
    r = api.post(url, headers=agency["headers"])
    assert r.status_code == 409 and "AI is turned off" in r.json()["detail"]
    status = api.get("/api/v1/investigations/status", headers=agency["headers"]).json()
    assert status["available"] is False and status["max_per_day"] == get_settings().investigator_max_per_day

    fake = FakeAI(lambda n, req: [("submit_diagnosis", diagnosis(recommended_action="no_action"))])
    inv = investigate_adset(db, agency["agency_id"], client_id, adset.id, client=fake)
    listed = api.get(f"/api/v1/investigations?client_id={client_id}", headers=agency["headers"]).json()
    assert [i["id"] for i in listed] == [str(inv.id)] and listed[0]["adset"] == "Noida - Image"
    one = api.get(f"/api/v1/investigations/{inv.id}", headers=agency["headers"]).json()
    assert one["steps"][0]["tool"] == "submit_diagnosis" and one["codes"]["CLIENT_01"] == "Sunrise"

    _, other = make_agency("Other Agency", "other@test.com")
    assert api.get(f"/api/v1/investigations/{inv.id}", headers=other).status_code == 404
    assert api.get("/api/v1/investigations", headers=other).json() == []
    assert api.post(url, headers=other).status_code == 404  # another agency's client


def test_adset_from_another_client_is_refused(agency, db):
    sunrise = uuid.UUID(agency["clients"]["act_1001"]["id"])
    careplus_adset = db.scalar(select(AdSet).where(AdSet.meta_adset_id == "3011"))
    fake = FakeAI(lambda n, req: [])
    with pytest.raises(InvestigatorUnavailable) as exc:
        investigate_adset(db, agency["agency_id"], sunrise, careplus_adset.id, client=fake)
    assert exc.value.status_code == 404 and fake.requests == []
