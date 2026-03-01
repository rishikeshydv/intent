from __future__ import annotations
from fastapi import FastAPI, Depends, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Any, Optional, List, Dict
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from datetime import timedelta

from services.auth import (
    require_api_key,
    require_user_session,
    normalize_email,
    hash_password,
    verify_password,
    issue_session_token,
    hash_session_token,
)
from storage.db import (
    init_db,
    fetch_feedback,
    get_run,
    get_features,
    create_run,
    create_oauth_state,
    consume_oauth_state,
    upsert_integration,
    get_integration,
    delete_integration,
    update_integration_sync,
)
from ingestion.slack import ingest_slack
from ingestion.gdrive import ingest_gdrive
from ingestion.gmail import ingest_gmail
from ingestion.outlook import ingest_outlook
from services.gmail_oauth import authorization_url as gmail_authorization_url, exchange_code as gmail_exchange_code
from services.outlook_oauth import authorization_url as outlook_authorization_url, exchange_code as outlook_exchange_code
from services.github_oauth import authorization_url as github_authorization_url, exchange_code as github_exchange_code, fetch_login as github_fetch_login
from processing.pipeline import run_pipeline_for_run
from models.feedback import FeedbackItemInput
from starlette.responses import HTMLResponse
from starlette.responses import StreamingResponse
import json as _json
import time
import subprocess

from config import settings


app = FastAPI()


def _api_datetime(v: Any) -> Any:
    if isinstance(v, datetime):
        dt = v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)
        return dt.isoformat().replace("+00:00", "Z")
    if isinstance(v, dict):
        return {k: _api_datetime(val) for k, val in v.items()}
    if isinstance(v, list):
        return [_api_datetime(item) for item in v]
    return v


def _token_file_exists(token_path: Optional[str]) -> bool:
    return bool(token_path and Path(str(token_path)).exists())


def _email_provider_connected(provider: str, email: str) -> bool:
    integ = get_integration(provider, email)
    if not integ:
        return False
    return _token_file_exists(integ.get("token_path"))


def _other_email_provider(provider: str) -> str:
    return "outlook" if provider == "gmail" else "gmail"


def _integration_status_payload(provider: str, email: str) -> dict:
    integ = get_integration(provider, email)
    if not integ:
        return {"provider": provider, "connected": False, "email": email}
    token_path = integ.get("token_path")
    if token_path and not _token_file_exists(token_path):
        out = {"provider": provider, "connected": False, "email": email, "reason": "token_missing"}
        meta = integ.get("metadata") or {}
        if provider == "github" and isinstance(meta, dict):
            out["repo"] = meta.get("selected_repo") or meta.get("repo")
            out["repos"] = meta.get("repos") if isinstance(meta.get("repos"), list) else []
            out["login"] = meta.get("login")
        return out

    meta = integ.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = _json.loads(meta)
        except Exception:
            meta = {}

    out = {
        "provider": provider,
        "connected": True,
        "email": email,
        "last_synced_at": integ.get("last_synced_at"),
        "updated_at": integ.get("updated_at"),
    }
    if provider == "github" and isinstance(meta, dict):
        repo = (meta.get("selected_repo") or meta.get("repo") or "").strip()
        repos = meta.get("repos") if isinstance(meta.get("repos"), list) else []
        out.update({"repo": repo or None, "repos": repos, "login": meta.get("login")})
    return _api_datetime(out)

def _cors_origins() -> list[str]:
    raw = (getattr(settings, "CORS_ALLOW_ORIGINS", "") or "").strip()
    if not raw:
        return ["http://localhost:3000", "http://127.0.0.1:3000"]
    return [o.strip() for o in raw.split(",") if o.strip()]


# CORS for UI + local development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class IngestSlackRequest(BaseModel):
    channels: list[str]
    since: Optional[str] = None


class IngestGDriveRequest(BaseModel):
    folder_id: str
    since: Optional[str] = None


class IngestBatchRequest(BaseModel):
    items: list[FeedbackItemInput]

class IngestGmailRequest(BaseModel):
    email: str
    query: str = ""
    since: Optional[str] = None
    max_items: int = 200


class IngestOutlookRequest(BaseModel):
    email: str
    query: str = ""
    since: Optional[str] = None
    max_items: int = 200


class AnalyzeRequest(BaseModel):
    sources: Optional[List[str]] = None
    since: Optional[str] = None
    params: Dict[str, Any] = {}


class AuthSignupRequest(BaseModel):
    email: str
    password: str
    name: Optional[str] = None
    remember: bool = True


class AuthLoginRequest(BaseModel):
    email: str
    password: str
    remember: bool = True


class AutopilotProfileRequest(BaseModel):
    email: str
    enabled: bool = False
    mode: str = "scheduled"
    interval_minutes: int = 30
    min_new_feedback: int = 1
    email_provider: str = "auto"
    max_items: int = 200
    query: str = ""
    security_mode: Optional[str] = None
    analyze_params: Dict[str, Any] = {"min_cluster_size": 2}


class AutopilotCheckNowRequest(BaseModel):
    email: str


@app.on_event("startup")
def _startup():
    init_db()
    try:
        from storage.db import reap_stale_running_agent_runs
        reap_stale_running_agent_runs(limit=500)
    except Exception:
        pass
    try:
        from services.autopilot import start_scheduler
        start_scheduler()
    except Exception:
        pass


@app.on_event("shutdown")
def _shutdown():
    try:
        from services.autopilot import stop_scheduler
        stop_scheduler()
    except Exception:
        pass


def _is_valid_email(email: str) -> bool:
    s = str(email or "").strip()
    return ("@" in s) and ("." in s.split("@")[-1]) and (" " not in s)


def _build_auth_response(user: dict, token: str, expires_at: datetime) -> dict:
    return _api_datetime({
        "token": token,
        "expires_at": expires_at,
        "user": {
            "id": user.get("id"),
            "email": user.get("email"),
            "name": user.get("name"),
            "status": (user.get("status") or "pending"),
            "approved": str(user.get("status") or "pending").strip().lower() == "active",
            "approval_source": user.get("approval_source"),
        },
    })


def _sync_auth_user_status(email: str) -> Optional[dict]:
    from services.admission import sync_user_approval_from_allowlist

    return sync_user_approval_from_allowlist(email)


def _raise_admission_http(e) -> None:
    payload = {
        "code": getattr(e, "code", "access_denied"),
        "message": str(e),
    }
    if isinstance(getattr(e, "data", None), dict):
        payload["data"] = _api_datetime(e.data)
    raise HTTPException(status_code=int(getattr(e, "status_code", 403) or 403), detail=payload)


def _require_agent_run_access(session: dict) -> None:
    from services.admission import AdmissionError, ensure_user_can_run_agent

    try:
        ensure_user_can_run_agent(normalize_email(session.get("email") or ""))
    except AdmissionError as e:
        _raise_admission_http(e)


def _require_autopilot_access(session: dict) -> None:
    from services.admission import AdmissionError, ensure_user_can_use_autopilot

    try:
        ensure_user_can_use_autopilot(normalize_email(session.get("email") or ""))
    except AdmissionError as e:
        _raise_admission_http(e)


def _require_identity_match(session: dict, identity_email: str) -> str:
    requested = normalize_email(identity_email)
    actual = normalize_email(session.get("email") or "")
    if not requested or not actual or requested != actual:
        raise HTTPException(status_code=403, detail="identity_mismatch")
    return requested


def _require_run_owner(agent_run_id: str, session: dict) -> dict:
    from storage.db import get_agent_run

    run = get_agent_run(agent_run_id)
    if not run:
        raise HTTPException(status_code=404, detail="not_found")
    run_email = normalize_email((run.get("input") or {}).get("email") or "")
    user_email = normalize_email(session.get("email") or "")
    if run_email and user_email and run_email != user_email:
        raise HTTPException(status_code=403, detail="run_access_denied")
    return _api_datetime(run)


@app.post("/auth/signup")
def auth_signup(payload: AuthSignupRequest, _=Depends(require_api_key)):
    from storage.db import create_app_user, create_app_user_session, get_app_user_by_email

    email = normalize_email(payload.email)
    if not _is_valid_email(email):
        raise HTTPException(status_code=400, detail="Invalid email")
    pw = str(payload.password or "")
    if len(pw) < int(getattr(settings, "AUTH_PASSWORD_MIN_LENGTH", 8)):
        raise HTTPException(status_code=400, detail=f"Password must be at least {settings.AUTH_PASSWORD_MIN_LENGTH} characters")
    existing = get_app_user_by_email(email)
    if existing:
        raise HTTPException(status_code=409, detail="Account already exists")

    user = create_app_user(
        email=email,
        password_hash=hash_password(pw),
        name=(str(payload.name or "").strip() or None),
        status="pending",
    )
    user = _sync_auth_user_status(email) or user
    remember = bool(payload.remember)
    days = int(settings.AUTH_SESSION_REMEMBER_DAYS if remember else settings.AUTH_SESSION_DAYS)
    expires_at = datetime.now(timezone.utc) + timedelta(days=max(1, days))
    raw_token = issue_session_token()
    create_app_user_session(
        user_id=user["id"],
        token_hash=hash_session_token(raw_token),
        expires_at=expires_at,
        remember=remember,
    )
    return _build_auth_response(user, raw_token, expires_at)


@app.post("/auth/login")
def auth_login(payload: AuthLoginRequest, _=Depends(require_api_key)):
    from storage.db import get_app_user_by_email, create_app_user_session

    email = normalize_email(payload.email)
    pw = str(payload.password or "")
    user = get_app_user_by_email(email)
    if not user or not verify_password(pw, str(user.get("password_hash") or "")):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    user = _sync_auth_user_status(email) or user

    remember = bool(payload.remember)
    days = int(settings.AUTH_SESSION_REMEMBER_DAYS if remember else settings.AUTH_SESSION_DAYS)
    expires_at = datetime.now(timezone.utc) + timedelta(days=max(1, days))
    raw_token = issue_session_token()
    create_app_user_session(
        user_id=user["id"],
        token_hash=hash_session_token(raw_token),
        expires_at=expires_at,
        remember=remember,
    )
    return _build_auth_response(user, raw_token, expires_at)


@app.get("/auth/me")
def auth_me(session=Depends(require_user_session), _=Depends(require_api_key)):
    user = _sync_auth_user_status(session.get("email") or "") or {}
    status = str(user.get("status") or session.get("status") or "pending").strip().lower()
    return _api_datetime({
        "user": {
            "id": session["user_id"],
            "email": session["email"],
            "name": user.get("name") or session.get("name"),
            "status": status,
            "approved": status == "active",
            "approval_source": user.get("approval_source") or session.get("approval_source"),
        },
        "expires_at": session.get("expires_at"),
        "remember": bool(session.get("remember")),
    })


@app.post("/auth/logout")
def auth_logout(session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import revoke_app_user_session

    revoke_app_user_session(session["session_id"])
    return {"ok": True}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ingest/slack")
def ingest_slack_route(payload: IngestSlackRequest, _=Depends(require_api_key)):
    items = ingest_slack(payload.channels, payload.since)
    return {"ingested": len(items)}


@app.post("/ingest/gdrive")
def ingest_gdrive_route(payload: IngestGDriveRequest, _=Depends(require_api_key)):
    items = ingest_gdrive(payload.folder_id, payload.since)
    return {"ingested": len(items)}


@app.post("/ingest/batch")
def ingest_batch_route(payload: IngestBatchRequest, _=Depends(require_api_key)):
    from ingestion.common import to_feedback_item
    from storage.db import insert_feedback

    rows = [
        to_feedback_item(
            source=i.source,
            source_id=i.source_id,
            text=i.text,
            author=i.author,
            timestamp=i.timestamp,
            metadata=i.metadata,
        )
        for i in payload.items
    ]
    insert_feedback(rows)
    return {"ingested": len(rows)}

@app.post("/ingest/gmail")
def ingest_gmail_route(payload: IngestGmailRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    integ = get_integration("gmail", payload.email)
    if not integ:
        raise HTTPException(status_code=400, detail="Gmail is not connected for this email. Call /connect/gmail/start first.")
    items = ingest_gmail(
        integ["token_path"],
        payload.query,
        payload.since,
        payload.max_items,
        identity_email=payload.email,
    )
    update_integration_sync("gmail", payload.email, datetime.now(timezone.utc), metadata={"last_ingested": len(items)})
    return {"ingested": len(items)}


@app.post("/ingest/outlook")
def ingest_outlook_route(payload: IngestOutlookRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    integ = get_integration("outlook", payload.email)
    if not integ:
        raise HTTPException(status_code=400, detail="Outlook is not connected for this email. Call /connect/outlook/start first.")
    items = ingest_outlook(
        integ["token_path"],
        payload.query,
        payload.since,
        payload.max_items,
        identity_email=payload.email,
    )
    update_integration_sync("outlook", payload.email, datetime.now(timezone.utc), metadata={"last_ingested": len(items)})
    return {"ingested": len(items)}


class GmailConnectStartRequest(BaseModel):
    email: str


@app.post("/connect/gmail/start")
def gmail_connect_start(payload: GmailConnectStartRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    _require_agent_run_access(session)
    # Provide a user-facing error (instead of a generic 500) when OAuth isn't configured.
    if not getattr(settings, "GMAIL_OAUTH_CLIENT_SECRET_JSON", None):
        raise HTTPException(
            status_code=400,
            detail=(
                "Gmail OAuth is not configured. Set GMAIL_OAUTH_CLIENT_SECRET_JSON "
                "(file path or raw JSON) and ensure GMAIL_OAUTH_REDIRECT_URI matches "
                "your OAuth client redirect URI."
            ),
        )
    # If already connected, return status.
    existing = get_integration("gmail", payload.email)
    if existing and _token_file_exists(existing.get("token_path")):
        return {"connected": True, "email": payload.email}
    other = _other_email_provider("gmail")
    if _email_provider_connected(other, payload.email):
        raise HTTPException(
            status_code=409,
            detail=f"{other.title()} is already connected. Disconnect {other.title()} first.",
        )

    state = str(uuid4())
    create_oauth_state("gmail", payload.email, state, metadata={})
    try:
        url = gmail_authorization_url(state, payload.email)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Failed to build Gmail OAuth URL. Check GMAIL_OAUTH_CLIENT_SECRET_JSON and GMAIL_OAUTH_REDIRECT_URI. ({str(e)})",
        )
    return {"connected": False, "email": payload.email, "auth_url": url, "state": state}


@app.get("/connect/gmail/callback")
def gmail_connect_callback(state: str, code: Optional[str] = None, error: Optional[str] = None):
    ui_url = getattr(settings, "UI_BASE_URL", "http://localhost:3000")

    def _page(title: str, body_html: str, email: str = "", status_code: int = 200, post_message: bool = False):
        payload_json = _json.dumps({"type": "intent:gmail_connected", "email": email})
        pm = "true" if post_message else "false"
        html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{title}</title>
  </head>
  <body style="margin:0;padding:24px;background:#f8f8f4;color:#191713;font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto">
    <div style="max-width:720px;margin:0 auto;border:1px solid rgba(0,0,0,0.10);border-radius:16px;background:#ffffff;box-shadow:0 10px 30px rgba(0,0,0,0.08);padding:20px">
      <div style="font-size:12px;letter-spacing:.18em;text-transform:uppercase;color:#6b6559">Intent</div>
      <h2 style="margin:8px 0 0 0">{title}</h2>
      <div style="margin-top:12px;line-height:1.5">{body_html}</div>
      <div style="margin-top:16px">
        <a href="{ui_url}" style="display:inline-block;padding:10px 12px;border-radius:12px;border:1px solid rgba(0,0,0,0.10);text-decoration:none;color:#191713">Return to UI</a>
      </div>
      <div style="margin-top:10px;color:#6b6559;font-size:12px">You can close this tab if it doesn't close automatically.</div>
    </div>

    <script>
      (function () {{
        try {{
          if ({pm} && window.opener) {{
            window.opener.postMessage({payload_json}, "*");
          }}
        }} catch (e) {{}}
        try {{ setTimeout(function () {{ window.close(); }}, 250); }} catch (e) {{}}
      }})();
    </script>
  </body>
</html>"""
        return HTMLResponse(html, status_code=status_code)

    if error:
        return _page("Gmail connect failed", f"<pre style=\"white-space:pre-wrap\">{error}</pre>", status_code=400)
    if not code:
        return _page("Missing authorization code", "<p>Google did not send an OAuth code back. Try connecting again.</p>", status_code=400)

    try:  # UNHANDLED: keep callback from returning a generic 500
        try:
            state_row = consume_oauth_state(state)
        except Exception as e:
            return _page(
                "Server error",
                "<p>Failed to read OAuth state from the database. Is Postgres running?</p>"
                + f"<pre style=\"white-space:pre-wrap\">{str(e)}</pre>",
                status_code=500,
            )
        if not state_row or state_row.get("provider") != "gmail":
            return _page("Invalid or expired state", "<p>This OAuth state is invalid or already consumed. Try again.</p>", status_code=400)

        email = state_row["email"]
        other = _other_email_provider("gmail")
        if _email_provider_connected(other, email):
            return _page(
                "Gmail connect blocked",
                f"<p>{other.title()} is already connected for this email.</p><p>Disconnect {other.title()} first, then try again.</p>",
                email=email,
                status_code=409,
            )
        meta = state_row.get("metadata") or {}
        if isinstance(meta, str):
            try:
                meta = _json.loads(meta)
            except Exception:
                meta = {}

        try:
            token_json = gmail_exchange_code(state, code)
        except Exception as e:
            # Most common causes: redirect URI mismatch, code already used/expired, OAuth consent restrictions.
            return _page(
                "Gmail connect failed",
                "<p>Token exchange failed.</p>" + f"<pre style=\"white-space:pre-wrap\">{str(e)}</pre>",
                email=email,
                status_code=400,
            )
        # Persist token under the configured store dir (mounted as a Railway volume in prod).
        token_path = Path(settings.GMAIL_TOKEN_STORE_DIR) / f"{email}.json"
        token_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            token_path.write_text(token_json)
            # Metadata is best-effort; scope list lives inside the token JSON.
            upsert_integration("gmail", email, str(token_path), metadata={})
        except Exception as e:
            return _page(
                "Gmail connect failed",
                "<p>Failed to persist OAuth token on the server.</p>" + f"<pre style=\"white-space:pre-wrap\">{str(e)}</pre>",
                email=email,
                status_code=500,
            )

        # If the state was created by the "agentic activate" flow, continue automatically.
        action = (meta.get("action") or "").strip()
        if action == "activate":
            since = meta.get("since")
            max_items = int(meta.get("max_items") or 200)
            query = meta.get("query") or ""
            analyze_params = meta.get("analyze_params") or {}
            analysis_run_id = meta.get("analysis_run_id")

            def _bg():
                items = ingest_gmail(
                    str(token_path),
                    query=query,
                    since=since,
                    max_items=max_items,
                    identity_email=email,
                )
                update_integration_sync(
                    "gmail",
                    email,
                    datetime.now(timezone.utc),
                    metadata={"last_ingested": len(items)},
                )
                if analysis_run_id:
                    fresh_ids = [str(i.get("id")) for i in (items or []) if i.get("id")]
                    scoped_params = dict(analyze_params or {})
                    scoped_params["integration_email"] = email.strip().lower()
                    scoped_params["feedback_ids"] = fresh_ids
                    run_pipeline_for_run(
                        analysis_run_id,
                        sources=["gmail"],
                        since=since,
                        params=scoped_params,
                    )

            threading.Thread(target=_bg, daemon=True).start()

            run_block = ""
            if analysis_run_id:
                run_block = (
                    f"<p style=\"margin:10px 0 0 0\">Analysis started: <code>{analysis_run_id}</code></p>"
                    f"<p style=\"margin:6px 0 0 0\"><a href=\"/runs/{analysis_run_id}\">/runs/{analysis_run_id}</a> and <a href=\"/features?run_id={analysis_run_id}\">/features</a></p>"
                )

            return _page(
                "Gmail connected",
                f"<p><b>{email}</b></p><p>Agent sync started.</p>{run_block}",
                email=email,
                post_message=True,
            )

        return _page(
            "Gmail connected",
            f"<p><b>{email}</b></p><p>You can now ingest Gmail feedback and run the agent.</p>",
            email=email,
            post_message=True,
        )

    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        # Show the error in the browser so debugging OAuth issues is actionable.
        return _page(
            "Server error",
            "<p>Unhandled exception in /connect/gmail/callback</p>"
            + f"<pre style=\"white-space:pre-wrap\">{str(e)}\n\n{tb}</pre>",
            status_code=500,
        )


class OutlookConnectStartRequest(BaseModel):
    email: str


@app.post("/connect/outlook/start")
def outlook_connect_start(payload: OutlookConnectStartRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    _require_agent_run_access(session)
    if not getattr(settings, "OUTLOOK_OAUTH_CLIENT_ID", None) or not getattr(settings, "OUTLOOK_OAUTH_CLIENT_SECRET", None):
        raise HTTPException(
            status_code=400,
            detail=(
                "Outlook OAuth is not configured. Set OUTLOOK_OAUTH_CLIENT_ID and "
                "OUTLOOK_OAUTH_CLIENT_SECRET (and OUTLOOK_OAUTH_REDIRECT_URI)."
            ),
        )
    existing = get_integration("outlook", payload.email)
    if existing:
        token_path = existing.get("token_path")
        if token_path and Path(str(token_path)).exists():
            return {"connected": True, "email": payload.email}
        # Token file can disappear on ephemeral filesystems; allow reconnect.
        # We intentionally continue to issue a fresh OAuth URL.
    other = _other_email_provider("outlook")
    if _email_provider_connected(other, payload.email):
        raise HTTPException(
            status_code=409,
            detail=f"{other.title()} is already connected. Disconnect {other.title()} first.",
        )

    state = str(uuid4())
    create_oauth_state("outlook", payload.email, state, metadata={})
    try:
        url = outlook_authorization_url(state, payload.email)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=(
                "Failed to build Outlook OAuth URL. Check OUTLOOK_OAUTH_CLIENT_ID / SECRET / REDIRECT_URI. "
                f"({str(e)})"
            ),
        )
    return {"connected": False, "email": payload.email, "auth_url": url, "state": state}


@app.get("/connect/outlook/callback")
def outlook_connect_callback(state: str, code: Optional[str] = None, error: Optional[str] = None):
    ui_url = getattr(settings, "UI_BASE_URL", "http://localhost:3000")

    def _page(title: str, body_html: str, email: str = "", status_code: int = 200, post_message: bool = False):
        payload_json = _json.dumps({"type": "intent:outlook_connected", "email": email})
        pm = "true" if post_message else "false"
        html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{title}</title>
  </head>
  <body style="margin:0;padding:24px;background:#f8f8f4;color:#191713;font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto">
    <div style="max-width:720px;margin:0 auto;border:1px solid rgba(0,0,0,0.10);border-radius:16px;background:#ffffff;box-shadow:0 10px 30px rgba(0,0,0,0.08);padding:20px">
      <div style="font-size:12px;letter-spacing:.18em;text-transform:uppercase;color:#6b6559">Intent</div>
      <h2 style="margin:8px 0 0 0">{title}</h2>
      <div style="margin-top:12px;line-height:1.5">{body_html}</div>
      <div style="margin-top:16px">
        <a href="{ui_url}" style="display:inline-block;padding:10px 12px;border-radius:12px;border:1px solid rgba(0,0,0,0.10);text-decoration:none;color:#191713">Return to UI</a>
      </div>
      <div style="margin-top:10px;color:#6b6559;font-size:12px">You can close this tab if it doesn't close automatically.</div>
    </div>

    <script>
      (function () {{
        try {{
          if ({pm} && window.opener) {{
            window.opener.postMessage({payload_json}, "*");
          }}
        }} catch (e) {{}}
        try {{ setTimeout(function () {{ window.close(); }}, 250); }} catch (e) {{}}
      }})();
    </script>
  </body>
</html>"""
        return HTMLResponse(html, status_code=status_code)

    if error:
        return _page("Outlook connect failed", f"<pre style=\"white-space:pre-wrap\">{error}</pre>", status_code=400)
    if not code:
        return _page("Missing authorization code", "<p>Microsoft did not send an OAuth code back. Try connecting again.</p>", status_code=400)

    try:
        state_row = consume_oauth_state(state)
    except Exception as e:
        return _page(
            "Server error",
            "<p>Failed to read OAuth state from the database. Is Postgres running?</p>"
            + f"<pre style=\"white-space:pre-wrap\">{str(e)}</pre>",
            status_code=500,
        )
    if not state_row or state_row.get("provider") != "outlook":
        return _page("Invalid or expired state", "<p>This OAuth state is invalid or already consumed. Try again.</p>", status_code=400)

    email = state_row["email"]
    other = _other_email_provider("outlook")
    if _email_provider_connected(other, email):
        return _page(
            "Outlook connect blocked",
            f"<p>{other.title()} is already connected for this email.</p><p>Disconnect {other.title()} first, then try again.</p>",
            email=email,
            status_code=409,
        )
    try:
        token_data = outlook_exchange_code(code=code)
    except Exception as e:
        return _page(
            "Outlook connect failed",
            "<p>Token exchange failed.</p>" + f"<pre style=\"white-space:pre-wrap\">{str(e)}</pre>",
            email=email,
            status_code=400,
        )

    token_path = Path(settings.OUTLOOK_TOKEN_STORE_DIR) / f"{email}.json"
    token_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        token_path.write_text(_json.dumps(token_data, indent=2), encoding="utf-8")
        upsert_integration("outlook", email, str(token_path), metadata={})
    except Exception as e:
        return _page(
            "Outlook connect failed",
            "<p>Failed to persist OAuth token on the server.</p>" + f"<pre style=\"white-space:pre-wrap\">{str(e)}</pre>",
            email=email,
            status_code=500,
        )

    return _page(
        "Outlook connected",
        f"<p><b>{email}</b></p><p>You can now ingest Outlook feedback and run the agent.</p>",
        email=email,
        post_message=True,
    )


class GmailAgentOnboardRequest(BaseModel):
    email: str
    since: Optional[str] = None
    max_items: int = 200
    auto_analyze: bool = True
    analyze_params: Dict[str, Any] = {}
    query: str = ""


@app.post("/agent/gmail/onboard")
def gmail_agent_onboard(payload: GmailAgentOnboardRequest, _=Depends(require_api_key)):
    """
    "Agentic" onboarding:
    - If not connected: return an auth_url
    - If connected: kick off a background sync (default query + optional since) and return immediately
    """
    existing = get_integration("gmail", payload.email)
    if not existing:
        state = str(uuid4())
        analysis_run_id = None
        if payload.auto_analyze:
            analysis_run_id = create_run(params=payload.analyze_params, status="running")
        create_oauth_state(
            "gmail",
            payload.email,
            state,
            metadata={
                "action": "activate",
                "since": payload.since,
                "max_items": payload.max_items,
                "query": payload.query,
                "analyze_params": payload.analyze_params,
                "analysis_run_id": analysis_run_id,
            },
        )
        url = gmail_authorization_url(state, payload.email)
        return {
            "connected": False,
            "email": payload.email,
            "auth_url": url,
            "state": state,
            "analysis_run_id": analysis_run_id,
        }

    # Default to incremental sync using last_synced_at if caller didn't specify `since`.
    since = payload.since
    if not since and existing.get("last_synced_at"):
        try:
            since = existing["last_synced_at"].isoformat()
        except Exception:
            since = None

    analysis_run_id = None
    if payload.auto_analyze:
        analysis_run_id = create_run(params=payload.analyze_params, status="running")

    def _bg_sync():
        items = ingest_gmail(
            existing["token_path"],
            query=payload.query or "",
            since=since,
            max_items=payload.max_items,
            identity_email=payload.email,
        )
        update_integration_sync("gmail", payload.email, datetime.now(timezone.utc), metadata={"last_ingested": len(items)})
        if analysis_run_id:
            fresh_ids = [str(i.get("id")) for i in (items or []) if i.get("id")]
            scoped_params = dict(payload.analyze_params or {})
            scoped_params["integration_email"] = payload.email.strip().lower()
            scoped_params["feedback_ids"] = fresh_ids
            run_pipeline_for_run(analysis_run_id, sources=["gmail"], since=since, params=scoped_params)

    threading.Thread(target=_bg_sync, daemon=True).start()
    return {
        "connected": True,
        "email": payload.email,
        "sync_started": True,
        "analysis_run_id": analysis_run_id,
    }


class GmailAgentSyncRequest(BaseModel):
    email: str
    since: Optional[str] = None
    max_items: int = 200
    query: str = ""


@app.post("/agent/gmail/sync")
def gmail_agent_sync(payload: GmailAgentSyncRequest, _=Depends(require_api_key)):
    """
    Background Gmail sync:
    - Uses last_synced_at if `since` isn't provided
    - Hard-capped to last 3 days by ingestion layer (GMAIL_MAX_LOOKBACK_DAYS)
    """
    integ = get_integration("gmail", payload.email)
    if not integ:
        raise HTTPException(status_code=400, detail="Gmail is not connected for this email.")

    since = payload.since
    if not since and integ.get("last_synced_at"):
        try:
            since = integ["last_synced_at"].isoformat()
        except Exception:
            since = None

    def _bg():
        items = ingest_gmail(
            integ["token_path"],
            query=payload.query or "",
            since=since,
            max_items=payload.max_items,
            identity_email=payload.email,
        )
        update_integration_sync("gmail", payload.email, datetime.now(timezone.utc), metadata={"last_ingested": len(items)})

    threading.Thread(target=_bg, daemon=True).start()
    return {"sync_started": True, "email": payload.email}


class GmailAgentActivateRequest(BaseModel):
    email: str
    since: Optional[str] = None
    max_items: int = 200
    query: str = ""
    analyze_params: Dict[str, Any] = {"min_cluster_size": 2}


@app.post("/agent/gmail/activate")
def gmail_agent_activate(payload: GmailAgentActivateRequest, _=Depends(require_api_key)):
    """
    Single-step "agentic" flow:
    - If not connected: returns auth_url (one browser approval) and remembers the desired action.
      After callback, it auto-syncs Gmail + runs analysis without another API call.
    - If connected: starts sync + analysis immediately and returns analysis_run_id.
    """
    existing = get_integration("gmail", payload.email)

    # Create the analysis run up front so the caller can poll immediately.
    analysis_run_id = create_run(params=payload.analyze_params, status="running")

    if not existing:
        state = str(uuid4())
        create_oauth_state(
            "gmail",
            payload.email,
            state,
            metadata={
                "action": "activate",
                "since": payload.since,
                "max_items": payload.max_items,
                "query": payload.query,
                "analyze_params": payload.analyze_params,
                "analysis_run_id": analysis_run_id,
            },
        )
        url = gmail_authorization_url(state, payload.email)
        return {
            "connected": False,
            "email": payload.email,
            "auth_url": url,
            "state": state,
            "analysis_run_id": analysis_run_id,
        }

    # Connected: do it now.
    # Default to incremental sync using last_synced_at if caller didn't specify `since`.
    since = payload.since
    if not since and existing.get("last_synced_at"):
        try:
            since = existing["last_synced_at"].isoformat()
        except Exception:
            since = None

    def _bg():
        items = ingest_gmail(
            existing["token_path"],
            query=payload.query or "",
            since=since,
            max_items=payload.max_items,
            identity_email=payload.email,
        )
        update_integration_sync(
            "gmail",
            payload.email,
            datetime.now(timezone.utc),
            metadata={"last_ingested": len(items)},
        )
        fresh_ids = [str(i.get("id")) for i in (items or []) if i.get("id")]
        scoped_params = dict(payload.analyze_params or {})
        scoped_params["integration_email"] = payload.email.strip().lower()
        scoped_params["feedback_ids"] = fresh_ids
        run_pipeline_for_run(analysis_run_id, sources=["gmail"], since=since, params=scoped_params)

    threading.Thread(target=_bg, daemon=True).start()
    return {"connected": True, "email": payload.email, "sync_started": True, "analysis_run_id": analysis_run_id}


@app.post("/analyze")
def analyze_route(payload: AnalyzeRequest, _=Depends(require_api_key)):
    run_id = create_run(params=payload.params, status="running")

    def _bg():
        run_pipeline_for_run(run_id, payload.sources, payload.since, payload.params)

    threading.Thread(target=_bg, daemon=True).start()
    return {"run_id": run_id}


class GitHubConnectPATRequest(BaseModel):
    email: str
    token: str
    repo: str  # owner/name


@app.post("/connect/github/pat")
def github_connect_pat(payload: GitHubConnectPATRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    _require_agent_run_access(session)
    from storage.db import upsert_integration
    from config import settings
    from pathlib import Path

    token_dir = Path(settings.GITHUB_TOKEN_STORE_DIR)
    token_dir.mkdir(parents=True, exist_ok=True)
    token_path = token_dir / f"{payload.email}.json"
    token_path.write_text(_json.dumps({"token": payload.token, "repo": payload.repo}, indent=2))
    # Normalize metadata shape so the rest of the system can rely on selection fields.
    upsert_integration(
        "github",
        payload.email,
        str(token_path),
        metadata={"repos": [payload.repo], "selected_repo": payload.repo, "repo": payload.repo},
    )
    return {"connected": True, "email": payload.email, "repo": payload.repo}

class GitHubConnectStartRequest(BaseModel):
    email: str


@app.post("/connect/github/start")
def github_connect_start(payload: GitHubConnectStartRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    _require_agent_run_access(session)
    if not getattr(settings, "GITHUB_OAUTH_CLIENT_ID", None) or not getattr(settings, "GITHUB_OAUTH_CLIENT_SECRET", None):
        raise HTTPException(
            status_code=400,
            detail=(
                "GitHub OAuth is not configured. Set GITHUB_OAUTH_CLIENT_ID and "
                "GITHUB_OAUTH_CLIENT_SECRET (and GITHUB_OAUTH_REDIRECT_URI)."
            ),
        )
    existing = get_integration("github", payload.email)
    if existing and _token_file_exists(existing.get("token_path")):
        return {"connected": True, "email": payload.email}
    if existing and not _token_file_exists(existing.get("token_path")):
        # Clean stale row so user can reconnect immediately.
        delete_integration("github", payload.email)

    state = str(uuid4())
    create_oauth_state("github", payload.email, state, metadata={})
    try:
        url = github_authorization_url(state)
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Failed to build GitHub OAuth URL. Check GITHUB_OAUTH_CLIENT_ID / SECRET / REDIRECT_URI. ({str(e)})",
        )
    return {"connected": False, "email": payload.email, "auth_url": url, "state": state}


@app.get("/connect/github/callback")
def github_connect_callback(state: str, code: Optional[str] = None, error: Optional[str] = None):
    ui_url = getattr(settings, "UI_BASE_URL", "http://localhost:3000")

    def _page(title: str, body_html: str, email: str = "", status_code: int = 200, post_message: bool = False):
        payload_json = _json.dumps({"type": "intent:github_connected", "email": email})
        pm = "true" if post_message else "false"
        html = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>{title}</title>
  </head>
  <body style="margin:0;padding:24px;background:#f8f8f4;color:#191713;font-family:ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto">
    <div style="max-width:720px;margin:0 auto;border:1px solid rgba(0,0,0,0.10);border-radius:16px;background:#ffffff;box-shadow:0 10px 30px rgba(0,0,0,0.08);padding:20px">
      <div style="font-size:12px;letter-spacing:.18em;text-transform:uppercase;color:#6b6559">Intent</div>
      <h2 style="margin:8px 0 0 0">{title}</h2>
      <div style="margin-top:12px;line-height:1.5">{body_html}</div>
      <div style="margin-top:16px">
        <a href="{ui_url}" style="display:inline-block;padding:10px 12px;border-radius:12px;border:1px solid rgba(0,0,0,0.10);text-decoration:none;color:#191713">Return to UI</a>
      </div>
      <div style="margin-top:10px;color:#6b6559;font-size:12px">You can close this tab if it doesn't close automatically.</div>
    </div>

    <script>
      (function () {{
        try {{
          if ({pm} && window.opener) {{
            window.opener.postMessage({payload_json}, "*");
          }}
        }} catch (e) {{}}
        try {{ setTimeout(function () {{ window.close(); }}, 250); }} catch (e) {{}}
      }})();
    </script>
  </body>
</html>"""
        return HTMLResponse(html, status_code=status_code)

    if error:
        return _page("GitHub connect failed", f"<pre style=\"white-space:pre-wrap\">{error}</pre>", status_code=400)
    if not code:
        return _page("Missing authorization code", "<p>GitHub did not send an OAuth code back. Try connecting again.</p>", status_code=400)

    try:
        state_row = consume_oauth_state(state)
    except Exception as e:
        return _page(
            "Server error",
            "<p>Failed to read OAuth state from the database. Is Postgres running?</p>"
            + f"<pre style=\"white-space:pre-wrap\">{str(e)}</pre>",
            status_code=500,
        )
    if not state_row or state_row.get("provider") != "github":
        return _page("Invalid or expired state", "<p>This OAuth state is invalid or already consumed. Try again.</p>", status_code=400)

    email = state_row["email"]

    try:
        tok = github_exchange_code(code=code, state=state)
        access_token = str(tok.get("access_token") or "").strip()
        if not access_token:
            raise RuntimeError("Missing access_token")
    except Exception as e:
        return _page(
            "GitHub connect failed",
            "<p>Token exchange failed.</p>" + f"<pre style=\"white-space:pre-wrap\">{str(e)}</pre>",
            email=email,
            status_code=400,
        )

    login = github_fetch_login(access_token) or ""
    token_dir = Path(settings.GITHUB_TOKEN_STORE_DIR)
    token_dir.mkdir(parents=True, exist_ok=True)
    token_path = token_dir / f"{email}.json"
    try:
        token_path.write_text(_json.dumps({"token": access_token, "login": login}, indent=2))
        upsert_integration("github", email, str(token_path), metadata={"login": login, "repos": [], "selected_repo": ""})
    except Exception as e:
        return _page(
            "GitHub connect failed",
            "<p>Failed to persist OAuth token on the server.</p>" + f"<pre style=\"white-space:pre-wrap\">{str(e)}</pre>",
            email=email,
            status_code=500,
        )

    return _page("GitHub connected", f"<p><b>{email}</b></p><p>Now select repositories in the UI.</p>", email=email, post_message=True)


@app.get("/connect/github/repos")
def github_list_repos(email: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    email = _require_identity_match(session, email)
    _require_agent_run_access(session)
    from services.github import list_repos

    integ = get_integration("github", email)
    if not integ:
        raise HTTPException(status_code=400, detail="GitHub is not connected for this email. Call /connect/github/start first.")
    token = ""
    try:
        p = Path(str(integ["token_path"]))
        token = (_json.loads(p.read_text()).get("token") or "").strip()
    except Exception:
        token = ""
    if not token:
        raise HTTPException(status_code=400, detail="GitHub token missing. Reconnect GitHub.")
    return {"repos": list_repos(token)}


class GitHubSelectReposRequest(BaseModel):
    email: str
    repos: List[str] = []
    selected_repo: Optional[str] = None


@app.post("/connect/github/select")
def github_select_repos(payload: GitHubSelectReposRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    _require_agent_run_access(session)
    from services.github import parse_repo

    integ = get_integration("github", payload.email)
    if not integ:
        raise HTTPException(status_code=400, detail="GitHub is not connected for this email.")
    repos = []
    for r in (payload.repos or []):
        rr = str(r or "").strip()
        if not rr:
            continue
        # Validate format early.
        parse_repo(rr)
        repos.append(rr)
    # Pick default selection.
    sel = (payload.selected_repo or "").strip()
    if sel:
        parse_repo(sel)
    if not sel and repos:
        sel = repos[0]

    meta = integ.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = _json.loads(meta)
        except Exception:
            meta = {}
    meta = dict(meta) if isinstance(meta, dict) else {}
    meta["repos"] = repos
    meta["selected_repo"] = sel
    # Keep legacy key for older code paths.
    if sel:
        meta["repo"] = sel
    upsert_integration("github", payload.email, str(integ["token_path"]), metadata=meta)
    return {"ok": True, "email": payload.email, "repos": repos, "selected_repo": sel}


@app.get("/connect/github/status")
def github_status(email: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    email = _require_identity_match(session, email)
    return _integration_status_payload("github", email)


@app.post("/connect/github/disconnect")
def github_disconnect(payload: EmailDisconnectRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    integ = get_integration("github", payload.email)
    if not integ:
        return {"disconnected": True, "provider": "github", "email": payload.email, "already_disconnected": True}

    token_path = integ.get("token_path")
    if token_path:
        try:
            p = Path(str(token_path))
            if p.exists():
                p.unlink()
        except Exception:
            pass

    delete_integration("github", payload.email)
    return {"disconnected": True, "provider": "github", "email": payload.email}


@app.get("/connect/gmail/status")
def gmail_status(email: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    email = _require_identity_match(session, email)
    return _integration_status_payload("gmail", email)


@app.get("/connect/outlook/status")
def outlook_status(email: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    email = _require_identity_match(session, email)
    return _integration_status_payload("outlook", email)


class EmailDisconnectRequest(BaseModel):
    email: str


def _disconnect_email_provider(provider: str, email: str) -> dict:
    integ = get_integration(provider, email)
    if not integ:
        return {"disconnected": True, "provider": provider, "email": email, "already_disconnected": True}

    token_path = integ.get("token_path")
    if token_path:
        try:
            p = Path(str(token_path))
            if p.exists():
                p.unlink()
        except Exception:
            # Non-fatal: DB row deletion is the source of truth.
            pass

    delete_integration(provider, email)
    return {"disconnected": True, "provider": provider, "email": email}


@app.post("/connect/gmail/disconnect")
def gmail_disconnect(payload: EmailDisconnectRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    return _disconnect_email_provider("gmail", payload.email)


@app.post("/connect/outlook/disconnect")
def outlook_disconnect(payload: EmailDisconnectRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    return _disconnect_email_provider("outlook", payload.email)


class AgentRunRequest(BaseModel):
    email: str
    email_provider: str = "auto"  # auto | gmail | outlook
    security_mode: Optional[str] = None  # mode0 | mode1 | mode2
    query: str = ""
    since: Optional[str] = None
    max_items: int = 200
    analyze_params: Dict[str, Any] = {"min_cluster_size": 2}


class AgentShareRequest(BaseModel):
    public: bool = False


class AgentSharePublishRequest(BaseModel):
    public: bool = True


class AgentInviteRequest(BaseModel):
    teammate_email: str
    inviter_email: Optional[str] = None
    note: str = ""


class SecurityProfileRequest(BaseModel):
    email: str
    mode: str


class AgentPrApproveRequest(BaseModel):
    email: str
    ttl_minutes: int = 20


def _enqueue_agent_run_with_policy(payload: AgentRunRequest, trigger: Optional[dict] = None) -> str:
    from storage.db import create_agent_run, append_agent_log
    from services.admission import AdmissionError, ensure_global_run_cap_available, ensure_user_can_run_agent
    from services.agent_runner import run_agent_flow
    from services.security_policy import load_policy

    try:
        ensure_user_can_run_agent(payload.email)
        ensure_global_run_cap_available()
    except AdmissionError as e:
        _raise_admission_http(e)

    policy = load_policy(email=payload.email, requested_mode=payload.security_mode)
    input_payload = {
        "email": payload.email,
        "email_provider": payload.email_provider,
        "security_mode": policy.mode,
        "policy_snapshot": policy.snapshot(),
        "query": payload.query,
        "since": payload.since,
        "max_items": payload.max_items,
        "analyze_params": payload.analyze_params,
    }
    if isinstance(trigger, dict):
        input_payload.update(trigger)

    run_id = create_agent_run(status="running", input_payload=input_payload)
    append_agent_log(run_id, "info", "Queued agent run", {"trigger_type": input_payload.get("trigger_type", "manual")})

    def _bg():
        run_agent_flow(
            agent_run_id=run_id,
            email=payload.email,
            email_provider=payload.email_provider,
            security_mode=policy.mode,
            query=payload.query,
            since=payload.since,
            max_items=payload.max_items,
            analyze_params=payload.analyze_params,
        )

    threading.Thread(target=_bg, daemon=True).start()
    return run_id


@app.get("/security/profile")
def security_profile_get(email: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    email = _require_identity_match(session, email)
    from storage.db import get_security_profile
    from services.security_policy import normalize_mode

    prof = get_security_profile(email)
    if not prof:
        return {"email": email, "mode": normalize_mode(None), "source": "default"}
    return {"email": email, "mode": normalize_mode(str(prof.get("mode"))), "source": "saved", "updated_at": prof.get("updated_at")}


@app.post("/security/profile")
def security_profile_set(payload: SecurityProfileRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    _require_agent_run_access(session)
    from storage.db import upsert_security_profile, append_security_audit_event
    from services.security_policy import normalize_mode

    mode = normalize_mode(payload.mode)
    prof = upsert_security_profile(payload.email, mode, metadata={"updated_via": "api"})
    append_security_audit_event(
        action="security_profile_update",
        outcome="allow",
        email=payload.email,
        details={"mode": mode},
    )
    return {"email": prof["email"], "mode": prof["mode"], "updated_at": prof["updated_at"]}


@app.get("/security/audit")
def security_audit_get(
    email: Optional[str] = None,
    run_id: Optional[str] = None,
    limit: int = 200,
    session=Depends(require_user_session),
    _=Depends(require_api_key),
):
    from storage.db import list_security_audit_events
    email = _require_identity_match(session, email or session.get("email") or "")
    return {"events": list_security_audit_events(email=email, run_id=run_id, limit=limit)}


@app.get("/autopilot/profile")
def autopilot_profile_get(email: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    email = _require_identity_match(session, email)
    from storage.db import get_autopilot_profile
    from services.autopilot import normalize_autopilot_mode, normalize_email_provider

    prof = get_autopilot_profile(email)
    if not prof:
        return _api_datetime({
            "email": email,
            "enabled": False,
            "mode": "scheduled",
            "interval_minutes": 30,
            "min_new_feedback": 1,
            "email_provider": "auto",
            "max_items": 200,
            "query": "",
            "security_mode": None,
            "analyze_params": {"min_cluster_size": 2},
            "source": "default",
        })
    prof["mode"] = normalize_autopilot_mode(prof.get("mode"))
    prof["email_provider"] = normalize_email_provider(prof.get("email_provider"))
    prof["source"] = "saved"
    return _api_datetime(prof)


@app.post("/autopilot/profile")
def autopilot_profile_set(payload: AutopilotProfileRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    from storage.db import upsert_autopilot_profile
    from services.autopilot import normalize_autopilot_mode, normalize_email_provider
    from services.security_policy import normalize_mode as normalize_security_mode

    mode = normalize_autopilot_mode(payload.mode)
    email_provider = normalize_email_provider(payload.email_provider)
    security_mode = normalize_security_mode(payload.security_mode) if payload.security_mode else None
    interval_minutes = max(5, min(int(payload.interval_minutes or 30), 24 * 60))
    min_new_feedback = max(1, min(int(payload.min_new_feedback or 1), 100))
    max_items = max(1, min(int(payload.max_items or 200), 500))
    analyze_params = payload.analyze_params if isinstance(payload.analyze_params, dict) else {"min_cluster_size": 2}
    if bool(payload.enabled):
        _require_autopilot_access(session)

    prof = upsert_autopilot_profile(
        payload.email,
        enabled=bool(payload.enabled),
        mode=mode,
        interval_minutes=interval_minutes,
        min_new_feedback=min_new_feedback,
        email_provider=email_provider,
        max_items=max_items,
        query=(payload.query or "").strip(),
        security_mode=security_mode,
        analyze_params=analyze_params,
        metadata={"updated_via": "api"},
    )
    prof["source"] = "saved"
    return _api_datetime(prof)


@app.post("/autopilot/check_now")
def autopilot_check_now(payload: AutopilotCheckNowRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    _require_autopilot_access(session)
    from services.autopilot import run_check_now

    result = run_check_now(payload.email)
    return {"ok": True, **result}


@app.get("/autopilot/events")
def autopilot_events_get(
    email: str,
    after_id: int = 0,
    limit: int = 100,
    session=Depends(require_user_session),
    _=Depends(require_api_key),
):
    email = _require_identity_match(session, email)
    from storage.db import list_autopilot_events

    return _api_datetime({"events": list_autopilot_events(email, after_id=after_id, limit=limit)})


@app.get("/dashboard/overview")
def dashboard_overview(email: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    email = _require_identity_match(session, email)
    from storage.db import (
        get_autopilot_profile,
        list_agent_runs_detailed_for_email,
        count_agent_runs_for_email_by_status,
        list_connected_integrations_for_email,
        list_autopilot_events,
    )

    runs = list_agent_runs_detailed_for_email(email, limit=50)
    counts = count_agent_runs_for_email_by_status(email)
    approvals_queue = [r for r in runs if str(r.get("status")) == "awaiting_review"]
    integrations = list_connected_integrations_for_email(email)
    integ_rows = []
    for row in integrations:
        prov = str(row.get("provider") or "")
        integ_rows.append(_integration_status_payload(prov, email))

    autopilot_row = get_autopilot_profile(email)
    autopilot = autopilot_row or {
        "email": email,
        "enabled": False,
        "mode": "scheduled",
        "interval_minutes": 30,
        "min_new_feedback": 1,
        "email_provider": "auto",
        "max_items": 200,
        "query": "",
        "analyze_params": {"min_cluster_size": 2},
    }
    autopilot["source"] = "saved" if autopilot_row else "default"

    return _api_datetime({
        "email": email,
        "autopilot": autopilot,
        "integrations": integ_rows,
        "runs": runs,
        "metrics": {
            "total_runs": len(runs),
            "pending_reviews": len(approvals_queue),
            "pr_created": int(counts.get("pr_created", 0)),
            "running": int(counts.get("running", 0)),
            "failed": int(counts.get("failed", 0)),
            "awaiting_review": int(counts.get("awaiting_review", 0)),
        },
        "approvals_queue": approvals_queue[:20],
        "autopilot_events": list_autopilot_events(email, after_id=0, limit=50),
    })


@app.post("/agent/run")
def agent_run(payload: AgentRunRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    payload.email = _require_identity_match(session, payload.email)
    _require_agent_run_access(session)
    run_id = _enqueue_agent_run_with_policy(payload, trigger={"trigger_type": "manual", "trigger_reason": "user_clicked_run_now"})
    return {"agent_run_id": run_id}


@app.get("/agent/runs")
def agent_runs(session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import list_agent_runs_detailed_for_email
    return _api_datetime({"runs": list_agent_runs_detailed_for_email(normalize_email(session["email"]), 50)})


@app.get("/agent/runs/{agent_run_id}")
def agent_run_get(agent_run_id: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    return _require_run_owner(agent_run_id, session)


@app.get("/agent/runs/{agent_run_id}/decision_pack")
def agent_run_decision_pack(agent_run_id: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_latest_agent_artifact
    _require_run_owner(agent_run_id, session)
    art = get_latest_agent_artifact(agent_run_id, "decision_pack")
    return art or {"status": "not_found"}


@app.get("/agent/runs/{agent_run_id}/decision_pack/markdown")
def agent_run_decision_pack_markdown(agent_run_id: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_latest_agent_artifact
    from services.decision_pack import decision_pack_markdown
    _require_run_owner(agent_run_id, session)
    art = get_latest_agent_artifact(agent_run_id, "decision_pack")
    if not art:
        raise HTTPException(status_code=404, detail="not_found")
    md = decision_pack_markdown(art.get("payload") or {})
    return Response(content=md, media_type="text/markdown; charset=utf-8")


@app.post("/agent/runs/{agent_run_id}/share")
def agent_run_share_create(agent_run_id: str, payload: AgentShareRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import upsert_agent_run_share, append_agent_log
    from services.share_links import build_run_share_snapshot, ui_share_url

    _require_run_owner(agent_run_id, session)

    snapshot = build_run_share_snapshot(agent_run_id)
    share = upsert_agent_run_share(agent_run_id, snapshot=snapshot, is_public=bool(payload.public))
    url = ui_share_url(share["token"])
    append_agent_log(agent_run_id, "info", "Share link ready", {"url": url, "public": share["is_public"]})
    return {
        "token": share["token"],
        "url": url,
        "is_public": bool(share["is_public"]),
        "created_at": share["created_at"],
        "updated_at": share["updated_at"],
        "snapshot": share.get("snapshot") or {},
    }


@app.get("/agent/runs/{agent_run_id}/share")
def agent_run_share_get(agent_run_id: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_agent_run_share_by_run
    from services.share_links import ui_share_url
    _require_run_owner(agent_run_id, session)
    share = get_agent_run_share_by_run(agent_run_id)
    if not share:
        return {"status": "not_found"}
    return {
        "token": share["token"],
        "url": ui_share_url(share["token"]),
        "is_public": bool(share["is_public"]),
        "created_at": share["created_at"],
        "updated_at": share["updated_at"],
        "snapshot": share.get("snapshot") or {},
    }


@app.post("/agent/runs/{agent_run_id}/share/publish")
def agent_run_share_publish(agent_run_id: str, payload: AgentSharePublishRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import set_agent_run_share_public, upsert_agent_run_share, append_agent_log
    from services.share_links import build_run_share_snapshot, ui_share_url

    _require_run_owner(agent_run_id, session)

    share = set_agent_run_share_public(agent_run_id, bool(payload.public))
    if not share:
        snapshot = build_run_share_snapshot(agent_run_id)
        share = upsert_agent_run_share(agent_run_id, snapshot=snapshot, is_public=bool(payload.public))

    url = ui_share_url(share["token"])
    append_agent_log(
        agent_run_id,
        "info",
        "Updated share visibility",
        {"url": url, "public": bool(share["is_public"])},
    )
    return {
        "token": share["token"],
        "url": url,
        "is_public": bool(share["is_public"]),
        "created_at": share["created_at"],
        "updated_at": share["updated_at"],
    }


@app.post("/agent/runs/{agent_run_id}/invite")
def agent_run_invite(agent_run_id: str, payload: AgentInviteRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_agent_run_share_by_run, upsert_agent_run_share, append_agent_log
    from services.share_links import build_run_share_snapshot, build_invite_mailto, ui_share_url

    _require_run_owner(agent_run_id, session)

    teammate_email = (payload.teammate_email or "").strip()
    if not teammate_email:
        raise HTTPException(status_code=400, detail="teammate_email is required")

    share = get_agent_run_share_by_run(agent_run_id)
    if not share:
        snapshot = build_run_share_snapshot(agent_run_id)
        share = upsert_agent_run_share(agent_run_id, snapshot=snapshot, is_public=False)

    share_url = ui_share_url(share["token"])
    snap = share.get("snapshot") or {}
    feature = snap.get("feature") if isinstance(snap.get("feature"), dict) else {}
    subject = feature.get("title") or "Intent run review"
    mailto = build_invite_mailto(teammate_email, share_url, title=str(subject), note=payload.note)

    append_agent_log(
        agent_run_id,
        "info",
        "Invite link created",
        {
            "teammate_email": teammate_email,
            "share_url": share_url,
            "inviter_email": (payload.inviter_email or "").strip(),
        },
    )
    return {
        "teammate_email": teammate_email,
        "token": share["token"],
        "is_public": bool(share["is_public"]),
        "share_url": share_url,
        "mailto_url": mailto,
    }


@app.get("/public/share/{token}")
def public_share_get(token: str):
    from storage.db import get_agent_run_share_by_token
    from services.share_links import ui_share_url

    share = get_agent_run_share_by_token(token)
    if not share:
        raise HTTPException(status_code=404, detail="not_found")
    return {
        "token": share["token"],
        "url": ui_share_url(share["token"]),
        "is_public": bool(share["is_public"]),
        "created_at": share["created_at"],
        "updated_at": share["updated_at"],
        "snapshot": share.get("snapshot") or {},
    }


@app.get("/public/examples")
def public_examples(limit: int = 10):
    from storage.db import list_public_agent_run_shares
    from services.share_links import ui_share_url

    rows = list_public_agent_run_shares(limit=limit)
    items = []
    for row in rows:
        snap = row.get("snapshot") or {}
        feature = snap.get("feature") if isinstance(snap.get("feature"), dict) else {}
        review = snap.get("review") if isinstance(snap.get("review"), dict) else {}
        verify = snap.get("verification") if isinstance(snap.get("verification"), dict) else {}
        items.append(
            {
                "token": row["token"],
                "url": ui_share_url(row["token"]),
                "updated_at": row.get("updated_at"),
                "created_at": row.get("created_at"),
                "build_id": snap.get("build_id"),
                "repo": snap.get("repo"),
                "title": feature.get("title") or "Feature proposal",
                "score": feature.get("score"),
                "summary": review.get("summary") or feature.get("rationale") or "",
                "verification_ok": bool(verify.get("ok")),
            }
        )
    return {"examples": items}


@app.get("/agent/runs/{agent_run_id}/patch")
def agent_run_patch(agent_run_id: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_latest_agent_artifact
    _require_run_owner(agent_run_id, session)
    art = get_latest_agent_artifact(agent_run_id, "patch")
    return art or {"status": "not_found"}


@app.get("/agent/runs/{agent_run_id}/patch/base")
def agent_run_patch_base(agent_run_id: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_latest_agent_artifact
    _require_run_owner(agent_run_id, session)

    art = get_latest_agent_artifact(agent_run_id, "patch")
    payload = art.get("payload") if isinstance(art, dict) else {}
    files = payload.get("files") if isinstance(payload, dict) else []
    if not isinstance(files, list) or not files:
        return {"files": []}

    repo_dir = (Path(settings.AGENT_WORKSPACE_DIR).resolve() / agent_run_id / "repo").resolve()
    out_files = []
    for f in files:
        if not isinstance(f, dict):
            continue
        rel_path = str(f.get("path") or "").strip().lstrip("/")
        if not rel_path:
            continue
        # Prevent path traversal.
        if ".." in Path(rel_path).parts:
            continue

        action = str(f.get("action") or "modify").strip().lower()
        base_content = ""
        if action == "modify" and repo_dir.exists():
            try:
                p = subprocess.run(
                    ["git", "show", f"HEAD:{rel_path}"],
                    cwd=str(repo_dir),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=10,
                    check=False,
                )
                if p.returncode == 0:
                    base_content = p.stdout or ""
            except Exception:
                base_content = ""
        out_files.append({"path": rel_path, "base_content": base_content})
    return {"files": out_files}


@app.get("/agent/runs/{agent_run_id}/review_pack")
def agent_run_review_pack(agent_run_id: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_latest_agent_artifact
    _require_run_owner(agent_run_id, session)
    art = get_latest_agent_artifact(agent_run_id, "review_pack")
    return art or {"status": "not_found"}


@app.get("/agent/runs/{agent_run_id}/repo_map")
def agent_run_repo_map(agent_run_id: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_latest_agent_artifact
    _require_run_owner(agent_run_id, session)
    art = get_latest_agent_artifact(agent_run_id, "repo_map")
    return art or {"status": "not_found"}


@app.get("/agent/runs/{agent_run_id}/verification")
def agent_run_verification(agent_run_id: str, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_latest_agent_artifact_like
    _require_run_owner(agent_run_id, session)
    art = get_latest_agent_artifact_like(agent_run_id, "verification_attempt_%")
    return art or {"status": "not_found"}


@app.post("/agent/runs/{agent_run_id}/pr/approve")
def agent_run_pr_approve(agent_run_id: str, payload: AgentPrApproveRequest, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import get_agent_run, create_pr_approval, append_agent_log, append_security_audit_event

    run = _require_run_owner(agent_run_id, session)
    run_mode = str((run.get("input") or {}).get("security_mode") or "mode2").strip().lower()
    if run_mode != "mode2":
        raise HTTPException(status_code=400, detail="PR approval is only required in mode2.")
    approver_email = _require_identity_match(session, payload.email)
    if not approver_email:
        raise HTTPException(status_code=400, detail="email is required")

    try:
        approval = create_pr_approval(agent_run_id, approved_by_email=approver_email, ttl_minutes=payload.ttl_minutes)
        append_agent_log(
            agent_run_id,
            "info",
            "PR action approved",
            {"approved_by": approver_email, "expires_at": str(approval["expires_at"])},
        )
        append_security_audit_event(
            action="pr_approve",
            outcome="allow",
            email=approver_email,
            run_id=agent_run_id,
            details={"expires_at": str(approval["expires_at"])},
        )
    except Exception as e:
        msg = str(e)
        try:
            append_agent_log(agent_run_id, "error", "PR action approval failed", {"error": msg})
        except Exception:
            pass
        try:
            append_security_audit_event(
                action="pr_approve",
                outcome="deny",
                email=approver_email or None,
                run_id=agent_run_id,
                details={"error": msg},
            )
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=f"pr_approval_failed: {msg}")
    return {
        "confirmation_token": approval["token"],
        "expires_at": approval["expires_at"],
        "approved_by": approval["approved_by_email"],
    }


@app.post("/agent/runs/{agent_run_id}/pr")
def agent_run_pr(agent_run_id: str, payload: Dict[str, Any], session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import (
        append_agent_log,
        update_agent_run,
        get_agent_run,
        consume_pr_approval,
        append_security_audit_event,
    )
    from services.agent_runner import create_pr_from_patch

    email = _require_identity_match(session, str(payload.get("email") or ""))
    draft = bool(payload.get("draft", True))
    patch = payload.get("patch") or {}
    confirmation_token = str(payload.get("confirmation_token") or "").strip()

    run = _require_run_owner(agent_run_id, session)
    run_mode = str((run.get("input") or {}).get("security_mode") or "mode2").strip().lower()
    if run_mode != "mode2":
        append_security_audit_event(
            action="pr_create",
            outcome="deny",
            email=email or None,
            run_id=agent_run_id,
            details={"reason": f"mode={run_mode}"},
        )
        raise HTTPException(status_code=403, detail=f"PR creation is disabled in {run_mode}.")

    approval = consume_pr_approval(agent_run_id, confirmation_token)
    if not approval:
        append_security_audit_event(
            action="pr_create",
            outcome="deny",
            email=email or None,
            run_id=agent_run_id,
            details={"reason": "missing_or_invalid_confirmation"},
        )
        raise HTTPException(status_code=403, detail="Missing or expired PR confirmation. Approve PR action first.")

    append_agent_log(agent_run_id, "info", "Creating PR", {"draft": draft})
    try:
        pr = create_pr_from_patch(agent_run_id, email=email, patch=patch, draft=draft)
    except Exception as e:
        msg = str(e)
        append_agent_log(agent_run_id, "error", "PR creation failed", {"error": msg})
        # Keep the run in a reviewable state; user can reconnect GitHub and retry.
        update_agent_run(agent_run_id, status="awaiting_review", output_payload={"error": msg})
        append_security_audit_event(
            action="pr_create",
            outcome="deny",
            email=email or None,
            run_id=agent_run_id,
            details={"error": msg},
        )
        raise HTTPException(status_code=400, detail=msg)
    prev_output = run.get("output") if isinstance(run.get("output"), dict) else {}
    next_output = dict(prev_output)
    next_output["pr_url"] = pr.get("html_url")
    update_agent_run(agent_run_id, status="pr_created", output_payload=next_output)
    append_agent_log(agent_run_id, "info", "PR created", {"url": pr.get("html_url")})
    append_security_audit_event(
        action="pr_create",
        outcome="allow",
        email=email or approval.get("approved_by_email"),
        run_id=agent_run_id,
        details={"url": pr.get("html_url"), "approved_by": approval.get("approved_by_email")},
    )
    return {"pr": pr}


@app.get("/agent/runs/{agent_run_id}/events")
def agent_run_events(agent_run_id: str, after_id: int = 0, session=Depends(require_user_session), _=Depends(require_api_key)):
    from storage.db import fetch_agent_logs
    _require_run_owner(agent_run_id, session)

    def gen():
        last = after_id
        while True:
            rows = fetch_agent_logs(agent_run_id, after_id=last, limit=200)
            for r in rows:
                last = int(r["id"])
                yield f"event: log\ndata: {_json.dumps(_api_datetime(r), default=str)}\n\n"
            time.sleep(0.5)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/runs/{run_id}")
def get_run_route(run_id: str, _=Depends(require_api_key)):
    run = get_run(run_id)
    return run or {"status": "not_found"}


@app.get("/features")
def get_features_route(run_id: str, _=Depends(require_api_key)):
    return {"features": get_features(run_id)}


@app.get("/feedback")
def get_feedback_route(
    source: Optional[str] = None,
    since: Optional[str] = None,
    email: Optional[str] = None,
    _=Depends(require_api_key),
):
    sources = [source] if source else None
    items = fetch_feedback(
        sources=sources,
        since=since,
        integration_email=((email or "").strip().lower() or None),
    )
    return {"items": items}
