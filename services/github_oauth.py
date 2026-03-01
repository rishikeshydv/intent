from __future__ import annotations

from typing import Optional

import requests

from config import settings


AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"


def _ensure_oauth_config() -> None:
    if not settings.GITHUB_OAUTH_CLIENT_ID or not settings.GITHUB_OAUTH_CLIENT_SECRET:
        raise RuntimeError("GITHUB_OAUTH_CLIENT_ID / GITHUB_OAUTH_CLIENT_SECRET not set.")


def authorization_url(state: str) -> str:
    _ensure_oauth_config()
    scope = (settings.GITHUB_OAUTH_SCOPES or "").strip()
    params = {
        "client_id": settings.GITHUB_OAUTH_CLIENT_ID,
        "redirect_uri": settings.GITHUB_OAUTH_REDIRECT_URI,
        "state": state,
    }
    if scope:
        params["scope"] = scope
    # GitHub uses query params for authorize; return a fully-qualified URL.
    r = requests.Request("GET", AUTHORIZE_URL, params=params).prepare()
    return str(r.url)


def exchange_code(code: str, state: str) -> dict:
    _ensure_oauth_config()
    r = requests.post(
        TOKEN_URL,
        headers={"Accept": "application/json"},
        data={
            "client_id": settings.GITHUB_OAUTH_CLIENT_ID,
            "client_secret": settings.GITHUB_OAUTH_CLIENT_SECRET,
            "code": code,
            "redirect_uri": settings.GITHUB_OAUTH_REDIRECT_URI,
            "state": state,
        },
        timeout=20,
    )
    r.raise_for_status()
    data = r.json() if r.content else {}
    if not isinstance(data, dict):
        raise RuntimeError("Unexpected GitHub token response.")
    if data.get("error"):
        msg = data.get("error_description") or data.get("error") or "GitHub OAuth error"
        raise RuntimeError(str(msg))
    if not data.get("access_token"):
        raise RuntimeError("GitHub OAuth token exchange returned no access_token.")
    return data


def fetch_login(access_token: str) -> Optional[str]:
    # Best-effort helper: fetch user login for display.
    try:
        r = requests.get(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=20,
        )
        r.raise_for_status()
        j = r.json()
        if isinstance(j, dict):
            login = j.get("login")
            return str(login) if login else None
    except Exception:
        return None
    return None

