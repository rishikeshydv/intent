from __future__ import annotations

from typing import Any

from google_auth_oauthlib.flow import Flow

from config import settings


SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def _ensure_client_secret() -> str:
    if not settings.GMAIL_OAUTH_CLIENT_SECRET_JSON:
        raise RuntimeError("GMAIL_OAUTH_CLIENT_SECRET_JSON not set.")
    return settings.GMAIL_OAUTH_CLIENT_SECRET_JSON


def build_flow(state: str) -> Flow:
    # In dev, this is usually a file path.
    # In prod (Railway/etc), it's convenient to provide the raw JSON in an env var.
    secret = _ensure_client_secret()
    try:
        import json
        from pathlib import Path

        if Path(secret).exists():
            flow = Flow.from_client_secrets_file(secret, scopes=SCOPES, state=state)
        else:
            cfg = json.loads(secret) if secret.strip().startswith("{") else {}
            if not isinstance(cfg, dict) or not cfg:
                raise RuntimeError("GMAIL_OAUTH_CLIENT_SECRET_JSON must be a file path or JSON.")
            flow = Flow.from_client_config(cfg, scopes=SCOPES, state=state)
    except Exception:
        # Fall back to file mode with the original value for clearer errors.
        flow = Flow.from_client_secrets_file(secret, scopes=SCOPES, state=state)
    flow.redirect_uri = settings.GMAIL_OAUTH_REDIRECT_URI
    return flow


def authorization_url(state: str, email: str) -> str:
    flow = build_flow(state)
    url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        login_hint=email,
    )
    return url


def exchange_code(state: str, code: str) -> str:
    flow = build_flow(state)
    flow.fetch_token(code=code)
    creds = flow.credentials
    # Persist in the canonical "authorized user" JSON format expected by
    # google.oauth2.credentials.Credentials.from_authorized_user_file().
    return creds.to_json()
