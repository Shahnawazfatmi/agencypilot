"""Meta webhook endpoint (Page object, 'leadgen' field).

Acknowledge fast, process in the background. Signature is verified on the raw body.
"""
import json
import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response

from app.agents.lead_capture import process_webhook_event, record_webhook_events
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.meta.webhooks import extract_leadgen_events, verify_signature

router = APIRouter(prefix="/webhooks", tags=["webhooks"])
log = logging.getLogger(__name__)


@router.get("/meta")
def verify_subscription(
    mode: str = Query(alias="hub.mode"),
    token: str = Query(alias="hub.verify_token"),
    challenge: str = Query(alias="hub.challenge"),
):
    s = get_settings()
    if mode == "subscribe" and s.meta_webhook_verify_token and token == s.meta_webhook_verify_token:
        return Response(content=challenge, media_type="text/plain")
    raise HTTPException(403, "Verification failed")


def _process(event_ids) -> None:
    with SessionLocal() as db:
        for event_id in event_ids:
            try:
                process_webhook_event(db, event_id)
            except Exception:  # never lose the event: it stays in webhook_events for retry
                log.exception("Failed to process webhook event %s", event_id)
                db.rollback()


@router.post("/meta")
async def receive(request: Request, background: BackgroundTasks):
    raw = await request.body()
    if not verify_signature(get_settings().meta_app_secret, raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(403, "Invalid signature")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid JSON")
    events = extract_leadgen_events(payload)
    if events:
        with SessionLocal() as db:
            ids = record_webhook_events(db, events)
        background.add_task(_process, ids)
    return {"received": len(events)}
