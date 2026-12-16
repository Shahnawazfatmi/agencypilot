"""Agent 2 - Lead Capture Agent (code, no AI).

Webhook -> fetch the lead from Meta -> link to the exact ad / ad set / client ->
encrypt the answers -> quality check -> alert sales.
Replaces: downloading lead CSVs from Meta and forwarding them to the sales team.
"""
import logging
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.lead_quality import assess_lead, mask, mask_name, normalize_city, parse_field_data
from app.core.audit import audit
from app.core.config import get_settings
from app.core.crypto import decrypt_json, encrypt_json
from app.core.db import utcnow
from app.meta.base import MetaAuthError, MetaError
from app.meta.factory import client_for_connection
from app.models import Ad, AdAccount, AdSet, Client, Lead, MetaConnection, WebhookEvent
from app.notify import send
from app.policy.schema import LeadRules
from app.policy.service import get_active_policy

log = logging.getLogger(__name__)


def record_webhook_events(db: Session, events: list[dict]) -> list[uuid.UUID]:
    ids = []
    for ev in events:
        row = WebhookEvent(event_type="leadgen", external_id=ev["leadgen_id"], payload=ev)
        db.add(row)
        db.flush()
        ids.append(row.id)
    db.commit()
    return ids


def _locate_ad(db: Session, meta_ad_id: str) -> tuple[Ad, AdAccount] | None:
    """Find which agency/account owns this ad. Webhooks are app-wide, so we map by ad ID."""
    if not meta_ad_id:
        return None
    row = db.execute(
        select(Ad, AdAccount)
        .join(AdAccount, AdAccount.id == Ad.ad_account_id)
        .where(Ad.meta_ad_id == meta_ad_id)
    ).first()
    return (row[0], row[1]) if row else None


def process_webhook_event(db: Session, event_id: uuid.UUID) -> str:
    """Process one stored leadgen event. Returns the final event status."""
    ev = db.get(WebhookEvent, event_id)
    if ev is None or ev.status in ("processed", "duplicate"):
        return ev.status if ev else "missing"
    ev.attempts += 1
    payload = ev.payload or {}
    located = _locate_ad(db, payload.get("ad_id", ""))
    if located is None:
        # Ad not synced yet (or belongs to nobody we manage): retried by the scheduler.
        ev.status = "unmapped"
        ev.error = "Ad not found in any synced ad account yet"
        db.commit()
        return ev.status
    ad, acct = located

    existing = db.scalar(
        select(Lead.id).where(Lead.agency_id == acct.agency_id, Lead.meta_lead_id == payload["leadgen_id"])
    )
    if existing:
        ev.status = "duplicate"
        ev.processed_at = utcnow()
        db.commit()
        return ev.status

    conn = db.get(MetaConnection, acct.connection_id)
    try:
        raw = client_for_connection(conn).get_lead(payload["leadgen_id"])
    except MetaAuthError as exc:
        ev.status, ev.error = "failed", f"Meta auth error: {exc}"
        db.commit()
        return ev.status
    except MetaError as exc:
        ev.status, ev.error = "failed", str(exc)
        db.commit()
        return ev.status

    lead = store_lead(db, acct, raw, page_id=payload.get("page_id"))
    ev.status = "processed"
    ev.processed_at = utcnow()
    ev.error = None
    db.commit()
    alert_sales(db, lead)
    return ev.status


def store_lead(db: Session, acct: AdAccount, raw: dict, page_id: str | None = None) -> Lead:
    created_time = None
    if raw.get("created_time"):
        try:
            created_time = datetime.fromisoformat(raw["created_time"])
        except ValueError:
            created_time = None
    adset = db.scalar(
        select(AdSet).where(AdSet.ad_account_id == acct.id, AdSet.meta_adset_id == str(raw.get("adset_id")))
    )
    parsed = parse_field_data(raw.get("field_data"))
    rules = get_active_policy(db, acct.agency_id, acct.client_id).leads if acct.client_id else None
    quality = assess_lead(db, acct.agency_id, acct.client_id, parsed, rules or LeadRules(), created_time)
    lead = Lead(
        agency_id=acct.agency_id,
        client_id=acct.client_id,
        ad_account_id=acct.id,
        adset_id=adset.id if adset else None,
        meta_lead_id=str(raw["id"]),
        meta_page_id=page_id,
        meta_form_id=raw.get("form_id"),
        meta_ad_id=raw.get("ad_id"),
        meta_adset_id=str(raw.get("adset_id")) if raw.get("adset_id") else None,
        meta_campaign_id=raw.get("campaign_id"),
        field_data_ciphertext=encrypt_json(raw.get("field_data") or []),
        city=normalize_city(parsed.city),
        phone_hash=quality.phone_hash,
        email_hash=quality.email_hash,
        quality_flags=quality.flags,
        is_junk_suspected=quality.is_junk_suspected,
        status="new",
        created_time=created_time,
    )
    db.add(lead)
    db.flush()
    audit(db, acct.agency_id, "lead.captured", actor_type="agent", actor_id="lead_capture",
          resource_type="lead", resource_id=lead.id,
          details={"meta_lead_id": lead.meta_lead_id, "flags": quality.flags})
    return lead


def alert_sales(db: Session, lead: Lead) -> None:
    s = get_settings()
    client = db.get(Client, lead.client_id) if lead.client_id else None
    adset = db.get(AdSet, lead.adset_id) if lead.adset_id else None
    parsed = parse_field_data(decrypt_json(lead.field_data_ciphertext) if lead.field_data_ciphertext else [])
    if s.lead_alerts_include_pii:
        who = f"{parsed.name or '-'} | {parsed.phone or '-'} | {parsed.email or '-'}"
    else:
        who = f"{mask_name(parsed.name) or '-'} | {mask(parsed.phone) or '-'} (open the dashboard for details)"
    flags = f"\nQuality flags: {', '.join(lead.quality_flags)}" if lead.quality_flags else ""
    send(
        f"New lead - {client.name if client else 'Unmapped account'}",
        f"{who}\nAd set: {adset.name if adset else lead.meta_adset_id}\nCity: {parsed.city or '-'}"
        f"{flags}\n{s.dashboard_url}/leads/{lead.id}",
    )


def backfill_lead_cities(db: Session, limit: int = 2000) -> int:
    """Fill Lead.city for leads stored before that column existed. Safe to run repeatedly."""
    leads = db.scalars(select(Lead).where(Lead.city.is_(None)).limit(limit)).all()
    for lead in leads:
        try:
            data = decrypt_json(lead.field_data_ciphertext) if lead.field_data_ciphertext else []
        except Exception:  # unreadable (for example encrypted with an old key): don't retry forever
            data = []
        lead.city = normalize_city(parse_field_data(data).city)
    db.commit()
    return len(leads)


def retry_unmapped(db: Session, max_attempts: int = 10) -> int:
    events = db.scalars(
        select(WebhookEvent).where(
            WebhookEvent.status.in_(("unmapped", "failed", "received")), WebhookEvent.attempts < max_attempts
        )
    ).all()
    done = 0
    for ev in events:
        if process_webhook_event(db, ev.id) == "processed":
            done += 1
    return done
