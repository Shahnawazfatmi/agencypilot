"""Meta webhook signature verification and leadgen payload parsing."""
import hashlib
import hmac


def verify_signature(app_secret: str, raw_body: bytes, signature_header: str | None) -> bool:
    """Validate X-Hub-Signature-256 ("sha256=<hex>") against the app secret."""
    if not app_secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.split("=", 1)[1])


def sign(app_secret: str, raw_body: bytes) -> str:
    """Helper for tests / the demo: produce a valid signature header."""
    return "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()


def extract_leadgen_events(payload: dict) -> list[dict]:
    """Return the 'leadgen' change values from a Page webhook payload."""
    events: list[dict] = []
    if payload.get("object") != "page":
        return events
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            if change.get("field") != "leadgen":
                continue
            value = change.get("value") or {}
            if value.get("leadgen_id"):
                events.append(
                    {
                        "leadgen_id": str(value["leadgen_id"]),
                        "page_id": str(value.get("page_id") or entry.get("id") or ""),
                        "form_id": str(value.get("form_id") or ""),
                        "ad_id": str(value.get("ad_id") or ""),
                        "adgroup_id": str(value.get("adgroup_id") or ""),
                        "created_time": value.get("created_time"),
                    }
                )
    return events
