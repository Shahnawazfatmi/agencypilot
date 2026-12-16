"""Database models.

Tenancy: every tenant-owned row carries agency_id, and every query filters by it.
Our own organisation is simply agency #1; brands / ad accounts are its clients.

Money conventions:
  * budgets (daily_budget etc.) are Meta minor units (paise for INR): Rs 2,000 -> 200000
  * spend from insights is stored in major units (rupees) as Numeric
"""
import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, JSONType, UTCDateTime, utcnow


def _id() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


def _agency_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("agencies.id"), index=True, nullable=False)


def _created() -> Mapped[datetime]:
    return mapped_column(UTCDateTime, default=utcnow, nullable=False)


# ---------------------------------------------------------------- tenancy
class Agency(Base):
    __tablename__ = "agencies"
    id: Mapped[uuid.UUID] = _id()
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(120), unique=True)
    kill_switch: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _created()


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _id()
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    full_name: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _created()


class AgencyMember(Base):
    __tablename__ = "agency_members"
    agency_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agencies.id"), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(30))  # owner|admin|media_buyer|analyst|sales


class Client(Base):
    __tablename__ = "clients"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    name: Mapped[str] = mapped_column(String(200))
    industry: Mapped[str | None] = mapped_column(String(100))
    timezone: Mapped[str] = mapped_column(String(60), default="Asia/Kolkata")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- Meta connection
class MetaConnection(Base):
    """Agency-level Meta credential (preferably a Business Manager system user)."""

    __tablename__ = "meta_connections"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    label: Mapped[str] = mapped_column(String(200))
    auth_type: Mapped[str] = mapped_column(String(30), default="system_user")
    meta_user_id: Mapped[str] = mapped_column(String(100))
    meta_user_name: Mapped[str | None] = mapped_column(String(200))
    token_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_version: Mapped[str] = mapped_column(String(50))
    scopes: Mapped[list | None] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|invalid|revoked
    token_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = _created()


class AdAccount(Base):
    __tablename__ = "ad_accounts"
    __table_args__ = (UniqueConstraint("agency_id", "meta_account_id"),)
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    connection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("meta_connections.id"))
    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"), index=True)
    meta_account_id: Mapped[str] = mapped_column(String(100))  # "act_123"
    name: Mapped[str | None] = mapped_column(String(200))
    currency: Mapped[str | None] = mapped_column(String(3))
    timezone: Mapped[str | None] = mapped_column(String(60))
    account_status: Mapped[int | None] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- ad structure
class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (UniqueConstraint("ad_account_id", "meta_campaign_id"),)
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    ad_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ad_accounts.id"), index=True)
    meta_campaign_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str | None] = mapped_column(String(255))
    objective: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str | None] = mapped_column(String(30))
    effective_status: Mapped[str | None] = mapped_column(String(30))
    daily_budget: Mapped[int | None] = mapped_column(BigInteger)  # set when campaign budget (CBO)
    synced_at: Mapped[datetime] = _created()


class AdSet(Base):
    __tablename__ = "ad_sets"
    __table_args__ = (UniqueConstraint("ad_account_id", "meta_adset_id"),)
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    ad_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ad_accounts.id"), index=True)
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("campaigns.id"))
    meta_adset_id: Mapped[str] = mapped_column(String(100), index=True)
    name: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str | None] = mapped_column(String(30))
    effective_status: Mapped[str | None] = mapped_column(String(30))
    daily_budget: Mapped[int | None] = mapped_column(BigInteger)
    lifetime_budget: Mapped[int | None] = mapped_column(BigInteger)
    optimization_goal: Mapped[str | None] = mapped_column(String(100))
    learning_status: Mapped[str | None] = mapped_column(String(30))  # LEARNING|SUCCESS|FAIL
    targeting: Mapped[dict | None] = mapped_column(JSONType)
    meta_created_time: Mapped[datetime | None] = mapped_column(UTCDateTime)
    synced_at: Mapped[datetime] = _created()


class Ad(Base):
    __tablename__ = "ads"
    __table_args__ = (UniqueConstraint("ad_account_id", "meta_ad_id"),)
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    ad_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ad_accounts.id"), index=True)
    adset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ad_sets.id"))
    meta_ad_id: Mapped[str] = mapped_column(String(100), index=True)
    name: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str | None] = mapped_column(String(30))
    effective_status: Mapped[str | None] = mapped_column(String(30))
    creative_id: Mapped[str | None] = mapped_column(String(100))
    synced_at: Mapped[datetime] = _created()


class DailyInsight(Base):
    """One row per object per day. Derived metrics (CPL, CTR...) are computed in code."""

    __tablename__ = "daily_insights"
    __table_args__ = (UniqueConstraint("ad_account_id", "level", "meta_object_id", "date"),)
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    ad_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ad_accounts.id"), index=True)
    level: Mapped[str] = mapped_column(String(10))  # adset|ad
    meta_object_id: Mapped[str] = mapped_column(String(100), index=True)
    adset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ad_sets.id"), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    spend: Mapped[float] = mapped_column(Numeric(18, 4), default=0)
    impressions: Mapped[int] = mapped_column(BigInteger, default=0)
    reach: Mapped[int] = mapped_column(BigInteger, default=0)
    clicks: Mapped[int] = mapped_column(BigInteger, default=0)
    leads: Mapped[int] = mapped_column(BigInteger, default=0)
    frequency: Mapped[float | None] = mapped_column(Float)
    fetched_at: Mapped[datetime] = _created()


class GeoInsight(Base):
    """Spend and leads per ad set per day per location (Meta's `region` breakdown).

    The location is where Meta *estimates* people were, not what the ad set targets, and it can
    differ from the city a lead types into the form. Kept separate from DailyInsight so the
    ad-set totals the rules use are never double counted.
    """

    __tablename__ = "geo_insights"
    __table_args__ = (UniqueConstraint("ad_account_id", "meta_adset_id", "date", "dimension", "location"),)
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    ad_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ad_accounts.id"), index=True)
    adset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ad_sets.id"), index=True)
    meta_adset_id: Mapped[str] = mapped_column(String(100))
    date: Mapped[date] = mapped_column(Date, index=True)
    dimension: Mapped[str] = mapped_column(String(20), default="region")  # region (later: country, city)
    location: Mapped[str] = mapped_column(String(200))
    spend: Mapped[float] = mapped_column(Numeric(18, 4), default=0)
    impressions: Mapped[int] = mapped_column(BigInteger, default=0)
    reach: Mapped[int] = mapped_column(BigInteger, default=0)
    clicks: Mapped[int] = mapped_column(BigInteger, default=0)
    leads: Mapped[int] = mapped_column(BigInteger, default=0)
    fetched_at: Mapped[datetime] = _created()


# ---------------------------------------------------------------- leads
class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (UniqueConstraint("agency_id", "meta_lead_id"),)
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"), index=True)
    ad_account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ad_accounts.id"))
    adset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ad_sets.id"), index=True)
    meta_lead_id: Mapped[str] = mapped_column(String(120))
    meta_page_id: Mapped[str | None] = mapped_column(String(120))
    meta_form_id: Mapped[str | None] = mapped_column(String(120))
    meta_ad_id: Mapped[str | None] = mapped_column(String(120))
    meta_adset_id: Mapped[str | None] = mapped_column(String(120))
    meta_campaign_id: Mapped[str | None] = mapped_column(String(120))
    field_data_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
    # City typed into the lead form, normalised ("Gurugram" -> "Gurgaon"), kept in plain text so
    # results can be counted by city without decrypting every lead. "" = the form had no city answer.
    city: Mapped[str | None] = mapped_column(String(100))
    phone_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    email_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    quality_flags: Mapped[list | None] = mapped_column(JSONType)
    is_junk_suspected: Mapped[bool] = mapped_column(Boolean, default=False)
    # new|contacted|qualified|junk|converted|lost
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)
    status_updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_time: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)
    received_at: Mapped[datetime] = _created()


class LeadStatusEvent(Base):
    __tablename__ = "lead_status_events"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class WebhookEvent(Base):
    """Raw leadgen notifications (IDs only - Meta does not send PII in the webhook)."""

    __tablename__ = "webhook_events"
    id: Mapped[uuid.UUID] = _id()
    source: Mapped[str] = mapped_column(String(30), default="meta")
    event_type: Mapped[str] = mapped_column(String(50))
    external_id: Mapped[str | None] = mapped_column(String(120), index=True)
    payload: Mapped[dict | None] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(20), default="received")  # received|processed|unmapped|failed|duplicate
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = _created()
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


# ---------------------------------------------------------------- policy & agents
class ClientPolicy(Base):
    __tablename__ = "client_policies"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    policy: Mapped[dict] = mapped_column(JSONType)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = _created()


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    client_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("clients.id"), index=True)
    agent: Mapped[str] = mapped_column(String(50))
    trigger: Mapped[str] = mapped_column(String(30), default="schedule")
    status: Mapped[str] = mapped_column(String(20), default="running")  # running|completed|failed
    summary: Mapped[dict | None] = mapped_column(JSONType)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = _created()
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Investigation(Base):
    """One run of the Investigator agent: the AI chose which data to check, then gave a diagnosis.

    Read-only: it never changes anything on Meta. An actionable proposal becomes a normal
    pending Recommendation that a person approves and the Safety Gateway re-checks.
    """

    __tablename__ = "investigations"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    adset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ad_sets.id"), index=True)
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id"))
    trigger: Mapped[str] = mapped_column(String(20), default="auto")  # auto|manual
    trigger_codes: Mapped[list] = mapped_column(JSONType, default=list)  # monitor findings that started it
    requested_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)  # running|completed|failed
    root_cause: Mapped[str | None] = mapped_column(String(60))
    confidence: Mapped[str | None] = mapped_column(String(10))  # low|medium|high
    summary: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list | None] = mapped_column(JSONType)
    recommended_action: Mapped[str | None] = mapped_column(String(40))
    action_params: Mapped[dict | None] = mapped_column(JSONType)
    expected_impact: Mapped[str | None] = mapped_column(Text)
    watch_next: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str | None] = mapped_column(Text)  # what happened to the proposal
    recommendation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    steps: Mapped[list] = mapped_column(JSONType, default=list)  # the agent's trace: tool, arguments, result
    codes: Mapped[dict] = mapped_column(JSONType, default=dict)  # code -> real name, as used in this run
    model: Mapped[str | None] = mapped_column(String(100))
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cached_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = _created()
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Recommendation(Base):
    """An action proposed by the Optimization Agent. Nothing changes on Meta until approved."""

    __tablename__ = "recommendations"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_runs.id"))
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("investigations.id"))
    ad_account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ad_accounts.id"))
    adset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ad_sets.id"), index=True)
    # pause_adset | resume_adset | update_budget | advice
    action_type: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict] = mapped_column(JSONType, default=dict)
    snapshot: Mapped[dict] = mapped_column(JSONType, default=dict)  # ad set state at analysis time
    evidence: Mapped[dict] = mapped_column(JSONType, default=dict)
    finding_codes: Mapped[list] = mapped_column(JSONType, default=list)
    title: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str] = mapped_column(Text)
    expected_daily_impact: Mapped[float | None] = mapped_column(Float)  # major currency units
    priority: Mapped[float] = mapped_column(Float, default=0)
    # pending|executed|rejected|blocked|failed|expired|info
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    policy_result: Mapped[dict | None] = mapped_column(JSONType)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = _created()


class Execution(Base):
    __tablename__ = "executions"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    recommendation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recommendations.id"), unique=True)
    adset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ad_sets.id"), index=True)
    action_type: Mapped[str] = mapped_column(String(40))
    request: Mapped[dict | None] = mapped_column(JSONType)
    before_state: Mapped[dict | None] = mapped_column(JSONType)
    after_state: Mapped[dict | None] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(20))  # succeeded|failed|unverified
    reconciled: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    executed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    executed_at: Mapped[datetime] = _created()


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("clients.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="daily")
    report_date: Mapped[date] = mapped_column(Date)
    facts: Mapped[dict] = mapped_column(JSONType)
    text: Mapped[str] = mapped_column(Text)
    generated_by: Mapped[str] = mapped_column(String(20))  # llm|template
    created_at: Mapped[datetime] = _created()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[uuid.UUID] = _id()
    agency_id: Mapped[uuid.UUID] = _agency_fk()
    actor_type: Mapped[str] = mapped_column(String(30))  # user|agent|system|webhook
    actor_id: Mapped[str | None] = mapped_column(String(120))
    event_type: Mapped[str] = mapped_column(String(100), index=True)
    resource_type: Mapped[str | None] = mapped_column(String(100))
    resource_id: Mapped[str | None] = mapped_column(String(120))
    details: Mapped[dict | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = _created()
