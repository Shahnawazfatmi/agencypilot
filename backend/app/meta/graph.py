"""Real Meta Graph API client (Marketing API + Lead Ads).

Check field names against the Graph API version set in META_API_VERSION when upgrading.
"""
import hashlib
import hmac
import json
import logging
from datetime import date

import httpx

from app.core.config import get_settings
from app.meta.base import (
    MetaAuthError,
    MetaError,
    MetaNotFoundError,
    MetaRateLimitError,
    MetaTimeoutError,
)

log = logging.getLogger(__name__)

ACCOUNT_FIELDS = "id,account_id,name,currency,timezone_name,account_status"
CAMPAIGN_FIELDS = "id,name,objective,status,effective_status,daily_budget,lifetime_budget"
ADSET_FIELDS = (
    "id,name,campaign_id,status,effective_status,daily_budget,lifetime_budget,"
    "optimization_goal,targeting,learning_stage_info,created_time,updated_time"
)
AD_FIELDS = "id,name,adset_id,campaign_id,status,effective_status,creative{id}"
INSIGHT_FIELDS = "campaign_id,adset_id,ad_id,spend,impressions,reach,clicks,frequency,actions"
LEAD_FIELDS = "id,created_time,ad_id,adset_id,campaign_id,form_id,field_data,is_organic"
GEO_INSIGHT_FIELDS = "adset_id,spend,impressions,reach,clicks,actions"

AUTH_CODES = {190, 102, 10, 200}
RATE_LIMIT_CODES = {4, 17, 32, 613, 80000, 80003, 80004, 80014}


class GraphMetaClient:
    def __init__(self, access_token: str, *, http: httpx.Client | None = None):
        s = get_settings()
        self._token = access_token
        self._base = f"https://graph.facebook.com/{s.meta_api_version}"
        self._app_secret = s.meta_app_secret
        self._http = http or httpx.Client(timeout=s.meta_http_timeout_seconds)

    # ------------------------------------------------------------ plumbing
    def _auth_params(self) -> dict:
        params = {"access_token": self._token}
        if self._app_secret:  # appsecret_proof hardens server-to-server calls
            params["appsecret_proof"] = hmac.new(
                self._app_secret.encode(), self._token.encode(), hashlib.sha256
            ).hexdigest()
        return params

    def _raise_for_error(self, resp: httpx.Response) -> None:
        if resp.status_code < 400:
            return
        try:
            err = resp.json().get("error", {})
        except ValueError:
            err = {}
        code, sub = err.get("code"), err.get("error_subcode")
        msg = err.get("message") or f"HTTP {resp.status_code}"
        if code in AUTH_CODES:
            raise MetaAuthError(msg, code=code, subcode=sub)
        if code in RATE_LIMIT_CODES:
            raise MetaRateLimitError(msg, code=code, subcode=sub)
        if resp.status_code == 404 or code == 803:
            raise MetaNotFoundError(msg, code=code, subcode=sub)
        raise MetaError(msg, code=code, subcode=sub)

    def _get(self, path: str, params: dict | None = None) -> dict:
        try:
            resp = self._http.get(f"{self._base}/{path}", params={**(params or {}), **self._auth_params()})
        except httpx.TimeoutException as exc:
            raise MetaTimeoutError(f"Timeout calling GET {path}") from exc
        except httpx.HTTPError as exc:
            raise MetaError(f"Network error calling GET {path}: {exc}") from exc
        self._raise_for_error(resp)
        return resp.json()

    def _get_all(self, path: str, params: dict | None = None, max_pages: int = 50) -> list[dict]:
        out: list[dict] = []
        data = self._get(path, {**(params or {}), "limit": 200})
        for _ in range(max_pages):
            out.extend(data.get("data", []))
            nxt = data.get("paging", {}).get("next")
            if not nxt:
                break
            try:
                resp = self._http.get(nxt)  # "next" already carries token and params
            except httpx.TimeoutException as exc:
                raise MetaTimeoutError(f"Timeout paging {path}") from exc
            self._raise_for_error(resp)
            data = resp.json()
        return out

    def _post(self, path: str, data: dict) -> dict:
        try:
            resp = self._http.post(f"{self._base}/{path}", data={**data, **self._auth_params()})
        except httpx.TimeoutException as exc:
            raise MetaTimeoutError(f"Timeout calling POST {path}") from exc
        except httpx.HTTPError as exc:
            raise MetaError(f"Network error calling POST {path}: {exc}") from exc
        self._raise_for_error(resp)
        return resp.json()

    # ------------------------------------------------------------ identity
    def get_me(self) -> dict:
        return self._get("me", {"fields": "id,name"})

    def get_permissions(self) -> list[str]:
        data = self._get("me/permissions")
        return [p["permission"] for p in data.get("data", []) if p.get("status") == "granted"]

    # ------------------------------------------------------------ read
    def get_ad_accounts(self) -> list[dict]:
        return self._get_all("me/adaccounts", {"fields": ACCOUNT_FIELDS})

    def get_campaigns(self, account_id: str) -> list[dict]:
        return self._get_all(f"{account_id}/campaigns", {"fields": CAMPAIGN_FIELDS})

    def get_adsets(self, account_id: str) -> list[dict]:
        return self._get_all(f"{account_id}/adsets", {"fields": ADSET_FIELDS})

    def get_ads(self, account_id: str) -> list[dict]:
        return self._get_all(f"{account_id}/ads", {"fields": AD_FIELDS})

    def get_insights(self, account_id: str, level: str, since: date, until: date) -> list[dict]:
        params = {
            "level": level,
            "fields": INSIGHT_FIELDS,
            "time_increment": 1,
            "time_range": json.dumps({"since": since.isoformat(), "until": until.isoformat()}),
        }
        return self._get_all(f"{account_id}/insights", params)

    def get_geo_insights(self, account_id: str, since: date, until: date) -> list[dict]:
        """Daily ad-set rows split by region (each row carries a "region" field).

        Meta estimates the region from where people were. Check with a real account which metrics
        come back with this breakdown: if lead actions are missing, the location rules stay quiet.
        """
        params = {
            "level": "adset",
            "fields": GEO_INSIGHT_FIELDS,
            "breakdowns": "region",
            "time_increment": 1,
            "time_range": json.dumps({"since": since.isoformat(), "until": until.isoformat()}),
        }
        return self._get_all(f"{account_id}/insights", params)

    def get_adset(self, adset_id: str) -> dict:
        return self._get(adset_id, {"fields": ADSET_FIELDS})

    def get_lead(self, lead_id: str) -> dict:
        return self._get(lead_id, {"fields": LEAD_FIELDS})

    # ------------------------------------------------------------ write
    def update_adset(self, adset_id: str, *, status: str | None = None, daily_budget: int | None = None) -> dict:
        data: dict = {}
        if status is not None:
            data["status"] = status
        if daily_budget is not None:
            data["daily_budget"] = str(int(daily_budget))
        if not data:
            raise ValueError("Nothing to update")
        return self._post(adset_id, data)
