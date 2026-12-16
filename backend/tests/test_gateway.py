"""Safety Gateway: every check that stands between a recommendation and a change on Meta."""
from sqlalchemy import func, select

from app.meta.fake import get_fake_world
from app.models import Execution, MetaConnection
from tests.conftest import make_rec


def approve(api, agency, rec):
    return api.post(f"/api/v1/recommendations/{rec.id}/approve", headers=agency["headers"])


def test_pause_executes_and_is_verified(api, agency, db):
    rec = make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})
    out = approve(api, agency, rec).json()
    assert out["status"] == "succeeded"
    assert out["before"]["status"] == "ACTIVE" and out["after"]["status"] == "PAUSED"
    assert get_fake_world().adsets["1013"]["status"] == "PAUSED"
    ex = db.scalar(select(Execution).where(Execution.recommendation_id == rec.id))
    assert ex.status == "succeeded"
    events = [a["event_type"] for a in api.get("/api/v1/audit", headers=agency["headers"]).json()]
    assert "execution.succeeded" in events


def test_budget_change_within_limits(api, agency, db):
    rec = make_rec(db, "1011", "update_budget", {"daily_budget": 220000})  # +10%
    assert approve(api, agency, rec).json()["status"] == "succeeded"
    assert get_fake_world().adsets["1011"]["daily_budget"] == "220000"


def test_budget_change_over_limit_is_blocked(api, agency, db):
    rec = make_rec(db, "1011", "update_budget", {"daily_budget": 300000})  # +50%, tampered
    out = approve(api, agency, rec).json()
    assert out["status"] == "blocked" and "budget_change_within_limits" in out["failed_checks"]
    assert get_fake_world().adsets["1011"]["daily_budget"] == "200000"
    assert get_fake_world().update_calls == []


def test_min_daily_budget(api, agency, db):
    rec = make_rec(db, "3012", "update_budget", {"daily_budget": 9000})  # Rs 90 < Rs 200 minimum
    out = approve(api, agency, rec).json()
    assert out["status"] == "blocked" and "min_daily_budget" in out["failed_checks"]


def test_agency_kill_switch_blocks(api, agency, db):
    api.post("/api/v1/agency/kill-switch", json={"enabled": True}, headers=agency["headers"])
    out = approve(api, agency, make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})).json()
    assert out["status"] == "blocked" and "agency_kill_switch" in out["failed_checks"]
    assert get_fake_world().update_calls == []


def test_client_kill_switch_and_policy_permissions(api, agency, db):
    cid = agency["clients"]["act_1001"]["id"]
    pol = api.get(f"/api/v1/clients/{cid}/policy", headers=agency["headers"]).json()["policy"]
    pol["safety"]["kill_switch"] = True
    pol["safety"]["allow_adset_pause"] = False
    api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"]).raise_for_status()
    out = approve(api, agency, make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})).json()
    assert {"client_kill_switch", "action_permitted_by_policy"} <= set(out["failed_checks"])


def test_learning_phase_blocks(api, agency, db):
    out = approve(api, agency, make_rec(db, "1015", "update_budget", {"daily_budget": 90000})).json()
    assert out["status"] == "blocked" and "not_in_learning_phase" in out["failed_checks"]


def test_stale_state_blocks(api, agency, db):
    rec = make_rec(db, "1011", "update_budget", {"daily_budget": 220000})
    get_fake_world().adsets["1011"]["daily_budget"] = "250000"  # someone changed it in Ads Manager
    out = approve(api, agency, rec).json()
    assert out["status"] == "blocked" and "state_unchanged_since_analysis" in out["failed_checks"]


def test_cooldown_blocks_second_change(api, agency, db):
    first = make_rec(db, "1011", "update_budget", {"daily_budget": 220000})
    assert approve(api, agency, first).json()["status"] == "succeeded"
    second = make_rec(db, "1011", "update_budget", {"daily_budget": 240000})
    out = approve(api, agency, second).json()
    assert out["status"] == "blocked" and "cooldown" in out["failed_checks"]


def test_daily_quota(api, agency, db):
    cid = agency["clients"]["act_1001"]["id"]
    pol = api.get(f"/api/v1/clients/{cid}/policy", headers=agency["headers"]).json()["policy"]
    pol["budget"]["max_actions_per_day"] = 1
    api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"]).raise_for_status()
    assert approve(api, agency, make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})).json()["status"] == "succeeded"
    out = approve(api, agency, make_rec(db, "1014", "pause_adset", {"status": "PAUSED"})).json()
    assert out["status"] == "blocked" and "daily_action_quota" in out["failed_checks"]


def test_account_daily_spend_limit(api, agency, db):
    cid = agency["clients"]["act_1002"]["id"]  # active budgets: 3000 + 2000 + 1500 = Rs 6,500
    pol = api.get(f"/api/v1/clients/{cid}/policy", headers=agency["headers"]).json()["policy"]
    pol["daily_spend_limit"] = 6600
    api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"]).raise_for_status()
    out = approve(api, agency, make_rec(db, "2011", "update_budget", {"daily_budget": 330000})).json()
    assert out["status"] == "blocked" and "account_daily_spend_limit" in out["failed_checks"]


def test_timeout_reconciled_when_change_was_applied(api, agency, db):
    get_fake_world().fail_next_update = "timeout_applied"
    out = approve(api, agency, make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})).json()
    assert out["status"] == "succeeded"
    assert db.scalar(select(Execution.reconciled)) is True
    assert len(get_fake_world().update_calls) == 1  # no blind retry


def test_timeout_reconciled_when_change_was_not_applied(api, agency, db):
    get_fake_world().fail_next_update = "timeout_not_applied"
    out = approve(api, agency, make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})).json()
    assert out["status"] == "failed" and "NOT applied" in out["error"]
    assert get_fake_world().adsets["1013"]["status"] == "ACTIVE"


def test_meta_rejects_change(api, agency, db):
    get_fake_world().fail_next_update = "error"
    out = approve(api, agency, make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})).json()
    assert out["status"] == "failed"


def test_revoked_connection_blocks(api, agency, db):
    conn_id = agency["connection"]["id"]
    api.delete(f"/api/v1/meta/connections/{conn_id}", headers=agency["headers"]).raise_for_status()
    out = approve(api, agency, make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})).json()
    assert out["status"] == "blocked" and "meta_connection_active" in out["failed_checks"]


def test_expired_token_blocks_and_marks_connection_invalid(api, agency, db):
    rec = make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})
    from app.core.crypto import encrypt_str

    conn = db.scalar(select(MetaConnection))
    conn.token_ciphertext = encrypt_str("fake-expired")
    db.commit()
    out = approve(api, agency, rec).json()
    assert out["status"] == "blocked" and "meta_read" in out["failed_checks"]
    db.expire_all()
    assert db.scalar(select(MetaConnection.status)) == "invalid"


def test_cannot_approve_twice(api, agency, db):
    rec = make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})
    assert approve(api, agency, rec).status_code == 200
    assert approve(api, agency, rec).status_code == 409
    assert db.scalar(select(func.count(Execution.id))) == 1


def test_reject(api, agency, db):
    rec = make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})
    r = api.post(f"/api/v1/recommendations/{rec.id}/reject", json={"note": "client asked to keep it"},
                 headers=agency["headers"])
    assert r.json()["status"] == "rejected"
    assert approve(api, agency, rec).status_code == 409
