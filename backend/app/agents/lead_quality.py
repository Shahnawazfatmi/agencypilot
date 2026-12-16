"""Agent 4 (part 1) - Lead quality checks (code, no AI).

Flags likely junk the moment a lead arrives so the sales team can skip it, and so
cost per *qualified* lead can be estimated before the sales team has reviewed everything.
The sales team's status (qualified / junk / converted) is always the final word.
"""
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.crypto import pii_hash
from app.models import Lead
from app.policy.schema import LeadRules

PHONE_KEYS = ("phone_number", "phone", "mobile", "mobile_number", "contact_number")
EMAIL_KEYS = ("email", "email_address", "work_email")
NAME_KEYS = ("full_name", "name", "first_name")
CITY_KEYS = ("city", "location", "your_city", "preferred_location")

TEST_PATTERNS = re.compile(r"(test lead|dummy data|\btest\b|\bdummy\b|asdf|qwerty|\bxyz\b|\babc\b)", re.I)
DISPOSABLE_DOMAINS = {
    "mailinator.com", "yopmail.com", "guerrillamail.com", "10minutemail.com", "tempmail.com",
    "temp-mail.org", "trashmail.com", "sharklasers.com", "getnada.com",
}

QUALIFIED_STATUSES = {"qualified", "converted", "lost"}
REVIEWED_STATUSES = QUALIFIED_STATUSES | {"junk"}
JUNK_FLAGS = {"invalid_phone", "duplicate", "test_lead", "disposable_email"}


@dataclass
class ParsedLead:
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    city: str | None = None
    answers: dict = field(default_factory=dict)


def parse_field_data(field_data: list[dict] | None) -> ParsedLead:
    answers: dict[str, str] = {}
    for item in field_data or []:
        values = item.get("values") or []
        answers[str(item.get("name", "")).lower()] = ", ".join(str(v) for v in values)

    def first(keys):
        for k in keys:
            if answers.get(k):
                return answers[k]
        return None

    return ParsedLead(first(NAME_KEYS), first(PHONE_KEYS), first(EMAIL_KEYS), first(CITY_KEYS), answers)


CITY_ALIASES = {
    "gurugram": "Gurgaon", "bengaluru": "Bangalore", "bombay": "Mumbai", "new delhi": "Delhi",
    "navi mumbai": "Mumbai", "greater noida": "Noida", "mysuru": "Mysore", "calcutta": "Kolkata",
    "madras": "Chennai", "poona": "Pune",
}


def normalize_city(raw: str | None) -> str:
    """Lead-form city in one spelling: "  gurugram," -> "Gurgaon". Returns "" when there is no answer."""
    text = re.sub(r"\s+", " ", str(raw or "")).strip(" .,;:-_/\\'\"")
    if not text:
        return ""
    key = text.lower()
    if key in CITY_ALIASES:
        return CITY_ALIASES[key]
    return text.title()[:100]


def normalize_phone(raw: str | None, country: str = "IN") -> str | None:
    """Return a normalized phone, or None if it does not look valid."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw)
    if country == "IN":
        if len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        if len(digits) != 10 or digits[0] not in "6789":
            return None
        if len(set(digits)) <= 2 or digits in ("9876543210", "6789012345"):
            return None
        return "+91" + digits
    return "+" + digits if 8 <= len(digits) <= 15 else None


@dataclass
class QualityResult:
    flags: list[str]
    phone_hash: str | None
    email_hash: str | None

    @property
    def is_junk_suspected(self) -> bool:
        return bool(JUNK_FLAGS.intersection(self.flags))


def assess_lead(
    db: Session,
    agency_id: uuid.UUID,
    client_id: uuid.UUID | None,
    parsed: ParsedLead,
    rules: LeadRules,
    created_time: datetime | None,
    exclude_lead_id: uuid.UUID | None = None,
) -> QualityResult:
    flags: list[str] = []

    phone = normalize_phone(parsed.phone, rules.phone_country)
    if parsed.phone and phone is None:
        flags.append("invalid_phone")
    if not parsed.phone and not parsed.email:
        flags.append("no_contact_details")

    email = (parsed.email or "").strip().lower() or None
    if email and email.split("@")[-1] in DISPOSABLE_DOMAINS:
        flags.append("disposable_email")

    text = " ".join(filter(None, [parsed.name, email]))
    if text and TEST_PATTERNS.search(text):
        flags.append("test_lead")

    if rules.allowed_cities and parsed.city:
        city = parsed.city.strip().lower()
        if not any(c.strip().lower() in city or city in c.strip().lower() for c in rules.allowed_cities):
            flags.append("out_of_area")

    phone_hash = pii_hash(phone) if phone else None
    email_hash = pii_hash(email) if email else None
    if client_id and (phone_hash or email_hash):
        since = (created_time or datetime.now().astimezone()) - timedelta(days=rules.duplicate_window_days)
        conds = []
        if phone_hash:
            conds.append(Lead.phone_hash == phone_hash)
        if email_hash:
            conds.append(Lead.email_hash == email_hash)
        q = select(Lead.id).where(
            Lead.agency_id == agency_id, Lead.client_id == client_id, or_(*conds), Lead.received_at >= since
        )
        if exclude_lead_id:
            q = q.where(Lead.id != exclude_lead_id)
        if db.scalar(q.limit(1)) is not None:
            flags.append("duplicate")

    return QualityResult(flags=flags, phone_hash=phone_hash, email_hash=email_hash)


def mask(value: str | None, keep: int = 4) -> str | None:
    if not value:
        return value
    if "@" in value:
        user, _, domain = value.partition("@")
        return (user[:1] + "***@" + domain) if user else "***@" + domain
    if len(value) <= keep:
        return "*" * len(value)
    return "*" * (len(value) - keep) + value[-keep:]


def mask_name(name: str | None) -> str | None:
    if not name:
        return name
    return " ".join(part[:1] + "***" for part in name.split())
