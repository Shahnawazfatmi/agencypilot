"""Tenant isolation, roles and secret handling."""
import json

from sqlalchemy import select

from app.models import MetaConnection
from tests.conftest import add_member, make_agency, make_rec


def test_other_agency_cannot_see_or_touch_clients(api, agency, db):
    _, other = make_agency("Other Agency", "other@test.com")
    client_id = agency["clients"]["act_1001"]["id"]

    assert api.get("/api/v1/clients", headers=other).json() == []
    assert api.get(f"/api/v1/clients/{client_id}", headers=other).status_code == 404
    assert api.get(f"/api/v1/clients/{client_id}/leads", headers=other).status_code == 404
    assert api.get(f"/api/v1/clients/{client_id}/performance", headers=other).status_code == 404
    assert api.get(f"/api/v1/clients/{client_id}/policy", headers=other).status_code == 404
    assert api.get("/api/v1/meta/ad-accounts", headers=other).json() == []
    assert api.get("/api/v1/meta/connections", headers=other).json() == []


def test_other_agency_cannot_link_or_approve(api, agency, db):
    _, other = make_agency("Other Agency", "other@test.com")
    acct_id = agency["connection"]["ad_accounts"][0]["id"]
    r = api.post(f"/api/v1/meta/ad-accounts/{acct_id}/link", json={"client_id": None}, headers=other)
    assert r.status_code == 404
    rec = make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})
    assert api.post(f"/api/v1/recommendations/{rec.id}/approve", headers=other).status_code == 404
    assert api.get("/api/v1/recommendations", headers=other).json() == []


def test_cannot_link_account_to_another_agencys_client(api, agency):
    _, other = make_agency("Other Agency", "other@test.com")
    other_client = api.post("/api/v1/clients", json={"name": "Theirs"}, headers=other).json()
    acct_id = agency["connection"]["ad_accounts"][0]["id"]
    r = api.post(f"/api/v1/meta/ad-accounts/{acct_id}/link", json={"client_id": other_client["id"]},
                 headers=agency["headers"])
    assert r.status_code == 404


def test_meta_token_is_never_returned_and_is_encrypted(api, agency, db):
    for path in ("/api/v1/meta/connections", "/api/v1/meta/ad-accounts", "/api/v1/audit"):
        assert "fake-token-abc" not in json.dumps(api.get(path, headers=agency["headers"]).json())
    conn = db.scalar(select(MetaConnection))
    assert b"fake-token-abc" not in conn.token_ciphertext


def test_invalid_token_is_rejected_on_connect(api, agency):
    r = api.post("/api/v1/meta/connections", json={"label": "x", "access_token": "fake-expired"},
                 headers=agency["headers"])
    assert r.status_code == 400


def test_roles(api, agency, db):
    analyst = add_member(api, agency["headers"], "analyst@test.com", "analyst")
    sales = add_member(api, agency["headers"], "sales@test.com", "sales")
    rec = make_rec(db, "1013", "pause_adset", {"status": "PAUSED"})
    assert api.post(f"/api/v1/recommendations/{rec.id}/approve", headers=analyst).status_code == 403
    assert api.post(f"/api/v1/recommendations/{rec.id}/approve", headers=sales).status_code == 403
    assert api.post("/api/v1/clients", json={"name": "x"}, headers=analyst).status_code == 403
    assert api.post("/api/v1/agency/kill-switch", json={"enabled": True}, headers=sales).status_code == 403
    # analyst can read
    assert api.get("/api/v1/dashboard", headers=analyst).status_code == 200


def test_unauthenticated_requests_rejected(api, agency):
    assert api.get("/api/v1/clients").status_code == 401
    assert api.get("/api/v1/clients", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_bootstrap_only_once(api, agency):
    r = api.post("/api/v1/auth/bootstrap", json={"agency_name": "Again", "email": "x@test.com",
                                                   "password": "password-12345"})
    assert r.status_code == 409


def test_policy_validation(api, agency):
    cid = agency["clients"]["act_1001"]["id"]
    pol = api.get(f"/api/v1/clients/{cid}/policy", headers=agency["headers"]).json()["policy"]
    pol["performance"]["max_cpl"] = 100  # below target 300
    assert api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"]).status_code == 422
    pol["performance"]["max_cpl"] = 600
    pol["safety"]["require_approval"] = False  # autonomy not allowed in MVP
    assert api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"]).status_code == 422
    pol["safety"]["require_approval"] = True
    r = api.put(f"/api/v1/clients/{cid}/policy", json=pol, headers=agency["headers"])
    assert r.status_code == 200 and r.json()["version"] == 2
