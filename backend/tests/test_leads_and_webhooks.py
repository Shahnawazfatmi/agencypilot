"""Lead webhooks, encryption, quality flags and PII masking."""
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.agents.lead_quality import normalize_phone
from app.meta.fake import get_fake_world
from app.meta.webhooks import sign
from app.models import Lead, WebhookEvent
from tests.conftest import add_member

SECRET = "test-app-secret"


def _send_lead(api, ad_id: str, fields: list[dict], lead_id: str | None = None) -> str:
    world = get_fake_world()
    lead_id = lead_id or world.new_lead(ad_id, fields, datetime.now(timezone.utc) - timedelta(days=1))
    body = json.dumps({"object": "page", "entry": [{"id": "p1", "changes": [
        {"field": "leadgen", "value": {"leadgen_id": lead_id, "page_id": "p1", "ad_id": ad_id}}]}]}).encode()
    r = api.post("/api/v1/webhooks/meta", content=body, headers={"X-Hub-Signature-256": sign(SECRET, body)})
    assert r.status_code == 200
    return lead_id


GOOD = [{"name": "full_name", "values": ["Rahul Sharma"]}, {"name": "phone_number", "values": ["+91 98765 12345"]},
        {"name": "email", "values": ["rahul@example.com"]}, {"name": "city", "values": ["Gurgaon"]}]


def test_webhook_rejects_bad_signature(api, agency, db):
    body = b'{"object":"page","entry":[]}'
    assert api.post("/api/v1/webhooks/meta", content=body).status_code == 403
    assert api.post("/api/v1/webhooks/meta", content=body,
                    headers={"X-Hub-Signature-256": "sha256=deadbeef"}).status_code == 403
    assert db.scalar(select(func.count(WebhookEvent.id))) == 0


def test_webhook_verification_handshake(api):
    ok = api.get("/api/v1/webhooks/meta", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me",
                                                   "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345"
    bad = api.get("/api/v1/webhooks/meta", params={"hub.mode": "subscribe", "hub.verify_token": "wrong",
                                                    "hub.challenge": "12345"})
    assert bad.status_code == 403


def test_lead_is_captured_encrypted_and_linked(api, agency, db):
    meta_lead_id = _send_lead(api, "10111", GOOD)
    lead = db.scalar(select(Lead).where(Lead.meta_lead_id == meta_lead_id))
    assert lead is not None
    assert str(lead.client_id) == agency["clients"]["act_1001"]["id"]
    assert lead.adset_id is not None and lead.meta_adset_id == "1011"
    assert b"Rahul" not in lead.field_data_ciphertext and b"98765" not in lead.field_data_ciphertext
    assert lead.quality_flags == [] and not lead.is_junk_suspected


def test_duplicate_webhook_creates_one_lead(api, agency, db):
    lead_id = _send_lead(api, "10111", GOOD)
    _send_lead(api, "10111", GOOD, lead_id=lead_id)
    assert db.scalar(select(func.count(Lead.id)).where(Lead.meta_lead_id == lead_id)) == 1


def test_quality_flags(api, agency, db):
    _send_lead(api, "10111", GOOD)
    dup = _send_lead(api, "10121", GOOD)  # same phone + email again
    bad = _send_lead(api, "10111", [{"name": "full_name", "values": ["test lead"]},
                                    {"name": "phone_number", "values": ["12345"]}])
    flags = {lid: db.scalar(select(Lead.quality_flags).where(Lead.meta_lead_id == lid)) for lid in (dup, bad)}
    assert "duplicate" in flags[dup]
    assert {"invalid_phone", "test_lead"} <= set(flags[bad])


def test_unknown_ad_is_kept_for_retry(api, agency, db):
    body = json.dumps({"object": "page", "entry": [{"id": "p1", "changes": [
        {"field": "leadgen", "value": {"leadgen_id": "777", "ad_id": "999999"}}]}]}).encode()
    api.post("/api/v1/webhooks/meta", content=body, headers={"X-Hub-Signature-256": sign(SECRET, body)})
    assert db.scalar(select(WebhookEvent.status).where(WebhookEvent.external_id == "777")) == "unmapped"


def test_pii_masked_by_default_and_reveal_restricted(api, agency):
    _send_lead(api, "10111", GOOD)
    cid = agency["clients"]["act_1001"]["id"]
    lead = api.get(f"/api/v1/clients/{cid}/leads", headers=agency["headers"]).json()[0]
    assert lead["phone"].endswith("2345") and "98765" not in lead["phone"]
    assert lead["name"] == "R*** S***"
    analyst = add_member(api, agency["headers"], "a@test.com", "analyst")
    assert api.get(f"/api/v1/leads/{lead['id']}?reveal=true", headers=analyst).status_code == 403
    full = api.get(f"/api/v1/leads/{lead['id']}?reveal=true", headers=agency["headers"]).json()
    assert full["phone"] == "+91 98765 12345"
    audit = api.get("/api/v1/audit", headers=agency["headers"]).json()
    assert any(a["event_type"] == "lead.pii_viewed" for a in audit)


def test_sales_status_update(api, agency):
    _send_lead(api, "10111", GOOD)
    cid = agency["clients"]["act_1001"]["id"]
    lead = api.get(f"/api/v1/clients/{cid}/leads", headers=agency["headers"]).json()[0]
    sales = add_member(api, agency["headers"], "s@test.com", "sales")
    r = api.patch(f"/api/v1/leads/{lead['id']}", json={"status": "qualified", "note": "site visit booked"},
                  headers=sales)
    assert r.status_code == 200
    detail = api.get(f"/api/v1/leads/{lead['id']}", headers=sales).json()
    assert detail["status"] == "qualified" and detail["history"][0]["to"] == "qualified"


def test_phone_normalization():
    assert normalize_phone("+91 98765 43211") == "+919876543211"
    assert normalize_phone("098765 43211") == "+919876543211"
    assert normalize_phone("12345") is None
    assert normalize_phone("9999999999") is None
    assert normalize_phone("5876543210") is None  # Indian mobiles start 6-9
