"""Interface shared by the real Graph API client and the fake simulator.

Only the Safety Gateway may call the write methods (update_adset). Agents receive data
from the database, never a Meta client or a token.
"""
from datetime import date
from typing import Protocol

# Lead action types, in order of preference, used to count leads from insights "actions".
LEAD_ACTION_TYPES = ("onsite_conversion.lead_grouped", "lead", "leadgen_grouped")


class MetaError(Exception):
    """Base class for Meta API failures."""

    def __init__(self, message: str, *, code: int | None = None, subcode: int | None = None):
        super().__init__(message)
        self.code = code
        self.subcode = subcode


class MetaAuthError(MetaError):
    """Token expired, revoked or missing permissions (Graph error code 190 / 10 / 200)."""


class MetaRateLimitError(MetaError):
    pass


class MetaNotFoundError(MetaError):
    pass


class MetaTimeoutError(MetaError):
    """The request may or may not have been applied: reconcile before retrying."""


class MetaClient(Protocol):
    # identity
    def get_me(self) -> dict: ...
    def get_permissions(self) -> list[str]: ...

    # read
    def get_ad_accounts(self) -> list[dict]: ...
    def get_campaigns(self, account_id: str) -> list[dict]: ...
    def get_adsets(self, account_id: str) -> list[dict]: ...
    def get_ads(self, account_id: str) -> list[dict]: ...
    def get_insights(self, account_id: str, level: str, since: date, until: date) -> list[dict]: ...
    def get_geo_insights(self, account_id: str, since: date, until: date) -> list[dict]: ...
    def get_adset(self, adset_id: str) -> dict: ...
    def get_lead(self, lead_id: str) -> dict: ...

    # write (Safety Gateway only)
    def update_adset(self, adset_id: str, *, status: str | None = None, daily_budget: int | None = None) -> dict: ...


def leads_from_actions(actions: list[dict] | None) -> int:
    if not actions:
        return 0
    by_type = {a.get("action_type"): a.get("value") for a in actions}
    for t in LEAD_ACTION_TYPES:
        if t in by_type and by_type[t] is not None:
            try:
                return int(float(by_type[t]))
            except (TypeError, ValueError):
                return 0
    return 0


def to_int(value, default: int | None = None) -> int | None:
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def to_float(value, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
