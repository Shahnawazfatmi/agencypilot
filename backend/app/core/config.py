"""Application settings, loaded from environment variables / .env file."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    database_url: str = "sqlite:///./agencypilot.db"
    cors_origins: str = "http://localhost:3000"
    dashboard_url: str = "http://localhost:3000"

    # Auth
    jwt_secret: str = "change-me-in-production"
    jwt_expire_minutes: int = 720

    # Encryption of Meta tokens and lead PII (Fernet key; KMS envelope encryption later)
    encryption_key: str = ""
    encryption_key_version: str = "v1"

    # Meta
    meta_mode: str = "fake"  # "fake" (built-in simulator) or "live" (real Graph API)
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_api_version: str = "v24.0"
    meta_webhook_verify_token: str = ""
    meta_http_timeout_seconds: float = 30.0
    insights_initial_days: int = 30
    insights_sync_days: int = 3

    # AI - only used to write summaries; numbers always come from code
    llm_enabled: bool = True
    llm_provider: str = "openai"  # openai | anthropic
    llm_mask_names: bool = True  # send client/ad set/campaign names to the AI as codes
    openai_api_key: str = ""
    openai_model: str = "gpt-6.3-astra"
    openai_reasoning_effort: str = "low"
    anthropic_model: str = "claude-opus-5-5"
    llm_max_calls_per_day: int = 20  # hard cap across all clients; beyond it reports use the template

    # Investigator agent (AI decides which data to check; read-only; OpenAI only)
    investigator_enabled: bool = True
    investigator_auto: bool = True  # investigate new problems found by the scheduled 3-hourly check
    investigator_max_per_day: int = 5  # hard cap on investigations (auto + manual) across all clients
    investigator_cooldown_hours: int = 24  # auto: don't re-investigate the same ad set sooner
    investigator_max_steps: int = 6  # AI rounds per investigation; the last round must give a diagnosis
    investigator_max_input_tokens: int = 60000  # per investigation; beyond it the AI must conclude
    investigator_reasoning_effort: str = "low"

    # Notifications (all optional; falls back to logging)
    slack_webhook_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    alert_email_to: str = ""
    lead_alerts_include_pii: bool = False

    # Scheduler
    report_hour_local: int = 8
    scheduler_timezone: str = "Asia/Kolkata"
    recommendation_ttl_hours: int = 48

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
