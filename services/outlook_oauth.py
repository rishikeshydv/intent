from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict

import requests

from config import settings


def _ensure_oauth_config() -> None:
    if not settings.OUTLOOK_OAUTH_CLIENT_ID or not settings.OUTLOOK_OAUTH_CLIENT_SECRET:
        raise RuntimeError("OUTLOOK_OAUTH_CLIENT_ID / OUTLOOK_OAUTH_CLIENT_SECRET not set.")


def _scopes() -> str:
    # Microsoft expects space-separated scopes.
    return " ".join((settings.OUTLOOK_OAUTH_SCOPES or "").strip().split())


def _oauth_base() -> str:
    return (settings.OUTLOOK_OAUTH_AUTHORITY or "https://login.microsoftonline.com/common").rstrip("/") + "/oauth2/v2.0"


def _normalize_token_payload(data: Dict) -> Dict:
    out = dict(data or {})
    expires_in = out.get("expires_in")
    try:
        sec = max(0, int(expires_in))
    except Exception:
        sec = 3600
    out["expires_at"] = (datetime.now(timezone.utc) + timedelta(seconds=sec)).isoformat()
    return out


def authorization_url(state: str, email: str) -> str:
    _ensure_oauth_config()
    params = {
        "client_id": settings.OUTLOOK_OAUTH_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": settings.OUTLOOK_OAUTH_REDIRECT_URI,
        "response_mode": "query",
        "scope": _scopes(),
        "state": state,
        "login_hint": email,
        "prompt": "select_account",
    }
    req = requests.Request("GET", f"{_oauth_base()}/authorize", params=params).prepare()
    return str(req.url)


def _token_request(payload: Dict) -> Dict:
    _ensure_oauth_config()
    body = {
        "client_id": settings.OUTLOOK_OAUTH_CLIENT_ID,
        "client_secret": settings.OUTLOOK_OAUTH_CLIENT_SECRET,
        "redirect_uri": settings.OUTLOOK_OAUTH_REDIRECT_URI,
        "scope": _scopes(),
    }
    body.update(payload)
    r = requests.post(
        f"{_oauth_base()}/token",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=body,
        timeout=30,
    )
    r.raise_for_status()
    data = r.json() if r.content else {}
    if not isinstance(data, dict):
        raise RuntimeError("Unexpected Outlook token response.")
    if data.get("error"):
        msg = data.get("error_description") or data.get("error") or "Outlook OAuth error"
        raise RuntimeError(str(msg))
    if not data.get("access_token"):
        raise RuntimeError("Outlook OAuth token exchange returned no access_token.")
    return _normalize_token_payload(data)


def exchange_code(code: str) -> Dict:
    return _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
        }
    )


def refresh_access_token(refresh_token: str) -> Dict:
    return _token_request(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }
    )
