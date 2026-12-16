"""AI calls must be rare: unchanged reports are reused and there is a hard daily cap.

The AI is replaced by a counter here, so these tests never touch a real API key.
"""
import uuid

import pytest

from app.agents import reporting
from app.core.config import get_settings


@pytest.fixture
def fake_ai(monkeypatch):
    calls = []

    def fake_write_text(system, prompt, **kwargs):
        calls.append(prompt)
        return f"AI summary #{len(calls)}"

    monkeypatch.setattr(reporting, "write_text", fake_write_text)
    return calls


def _report(db, agency, acct):
    return reporting.generate_daily_report(db, agency["agency_id"], uuid.UUID(agency["clients"][acct]["id"]),
                                           notify=False)


def test_unchanged_report_reuses_ai_text(agency, db, fake_ai):
    first = _report(db, agency, "act_1001")
    second = _report(db, agency, "act_1001")
    assert len(fake_ai) == 1
    assert first.generated_by == second.generated_by == "llm"
    assert second.text == first.text


def test_changed_numbers_trigger_a_new_call(api, agency, db, fake_ai):
    _report(db, agency, "act_1001")
    cid = agency["clients"]["act_1001"]["id"]
    api.post(f"/api/v1/agents/run/{cid}", json={"sync": False, "report": False}, headers=agency["headers"])
    _report(db, agency, "act_1001")  # new pending recommendations -> facts changed
    assert len(fake_ai) == 2


def test_daily_cap_stops_ai_calls(agency, db, fake_ai, monkeypatch):
    monkeypatch.setattr(get_settings(), "llm_max_calls_per_day", 2)
    reports = [_report(db, agency, acct) for acct in ("act_1001", "act_1002", "act_1003")]
    assert len(fake_ai) == 2
    assert [r.generated_by for r in reports] == ["llm", "llm", "template"]


def test_names_are_masked_before_ai_and_restored_after(agency, db, monkeypatch):
    seen = {}

    def fake_write_text(system, prompt, **kwargs):
        seen["prompt"] = prompt
        return "Pause ADSET_05 in CLIENT_01 today."  # codes the AI was given

    monkeypatch.setattr(reporting, "write_text", fake_write_text)
    r = _report(db, agency, "act_1001")
    assert "Sunrise" not in seen["prompt"] and "Noida" not in seen["prompt"] and "Gurgaon" not in seen["prompt"]
    assert "CLIENT_01" in seen["prompt"]
    assert r.generated_by == "llm" and "Sunrise" in r.text and "ADSET_" not in r.text


def test_mangled_codes_fall_back_to_template(agency, db, monkeypatch):
    monkeypatch.setattr(reporting, "write_text", lambda *a, **k: "Check ADSET_99 now.")
    assert _report(db, agency, "act_1001").generated_by == "template"
