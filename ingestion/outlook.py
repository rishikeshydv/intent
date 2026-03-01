from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import json as _json
import re
from typing import Dict, Optional

import requests

from config import settings
from ingestion.common import to_feedback_item, write_raw
from ingestion.email_feedback_classifier import classify_feedback_email
from services.outlook_oauth import refresh_access_token
from storage.db import insert_feedback


GRAPH_BASE = "https://graph.microsoft.com/v1.0"


def _safe_read_json(path: Path) -> Dict:
    try:
        data = _json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise RuntimeError(f"Invalid Outlook token JSON at {path}: {str(e)}")
    if not isinstance(data, dict):
        raise RuntimeError(f"Invalid Outlook token JSON at {path}: expected object.")
    return data


def _parse_iso(dt: str) -> datetime:
    s = (dt or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    parsed = datetime.fromisoformat(s)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _token_expired(token: Dict) -> bool:
    expires_at = str(token.get("expires_at") or "").strip()
    if not expires_at:
        return False
    try:
        exp = _parse_iso(expires_at)
    except Exception:
        return False
    # Refresh early to avoid edge races on long list operations.
    return datetime.now(timezone.utc) >= (exp - timedelta(seconds=90))


def _persist_token(path: Path, token: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json.dumps(token, indent=2), encoding="utf-8")


def _ensure_access_token(token_path: Path) -> Dict:
    if not token_path.exists():
        raise RuntimeError(
            f"Outlook token not found at {token_path}. Connect first via /connect/outlook/start."
        )

    token = _safe_read_json(token_path)
    access_token = str(token.get("access_token") or "").strip()
    refresh_token = str(token.get("refresh_token") or "").strip()

    if access_token and not _token_expired(token):
        return token

    if not refresh_token:
        raise RuntimeError("Outlook credentials are expired and missing refresh_token. Reconnect Outlook.")

    fresh = refresh_access_token(refresh_token)
    if not fresh.get("refresh_token"):
        fresh["refresh_token"] = refresh_token
    _persist_token(token_path, fresh)
    return fresh


def _strip_html(html: str) -> str:
    cleaned = re.sub(r"(?is)<(script|style).*?>.*?</\\1>", " ", html or "")
    cleaned = re.sub(r"(?is)<br\\s*/?>", "\n", cleaned)
    cleaned = re.sub(r"(?is)</p\\s*>", "\n", cleaned)
    cleaned = re.sub(r"(?is)<.*?>", " ", cleaned)
    return re.sub(r"[ \\t]+", " ", cleaned).strip()


def _default_query() -> str:
    return (settings.OUTLOOK_FEEDBACK_QUERY or "").strip()


def _keyword_tokens(q: str) -> list:
    raw = re.findall(r"[a-zA-Z0-9']+", (q or "").lower())
    stop = {"and", "or", "the", "for", "with", "that", "this", "from"}
    return [t for t in raw if len(t) >= 3 and t not in stop]


def _iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _graph_get(url: str, access_token: str, params: Optional[Dict] = None) -> Dict:
    r = requests.get(
        url,
        headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        params=params,
        timeout=30,
    )
    r.raise_for_status()
    data = r.json() if r.content else {}
    return data if isinstance(data, dict) else {}


def _scoped_source_id(identity_email: Optional[str], message_id: str) -> str:
    base = (message_id or "").strip()
    if not base:
        return base
    if not identity_email:
        return base
    return f"{identity_email.strip().lower()}::{base}"


def ingest_outlook(
    token_path: str,
    query: str = "",
    since: Optional[str] = None,
    max_items: int = 200,
    identity_email: Optional[str] = None,
) -> list:
    token_file = Path(token_path)
    token = _ensure_access_token(token_file)
    access_token = str(token.get("access_token") or "").strip()
    if not access_token:
        raise RuntimeError("Outlook token missing access_token. Reconnect Outlook.")

    query_text = (query or "").strip() or _default_query()
    tokens = _keyword_tokens(query_text)

    lookback_days = max(0, int(getattr(settings, "OUTLOOK_MAX_LOOKBACK_DAYS", 3)))
    lookback_start = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    if since:
        dt = _parse_iso(since)
        if dt < lookback_start:
            dt = lookback_start
    else:
        dt = lookback_start

    params = {
        "$select": "id,subject,from,receivedDateTime,bodyPreview,body,conversationId,internetMessageId",
        "$top": str(min(50, max_items)),
        "$orderby": "receivedDateTime desc",
        "$filter": f"receivedDateTime ge {_iso_z(dt)}",
    }

    items = []
    fetched = 0
    next_url = f"{GRAPH_BASE}/{settings.OUTLOOK_USER}/messages"
    next_params = params

    while next_url and fetched < max_items:
        data = _graph_get(next_url, access_token=access_token, params=next_params)
        next_params = None

        messages = data.get("value") or []
        if not messages:
            break

        for m in messages:
            message_id = str(m.get("id") or "").strip()
            if not message_id:
                continue

            subject = str(m.get("subject") or "").strip()
            preview = str(m.get("bodyPreview") or "").strip()
            body_obj = m.get("body") or {}
            body_content = str(body_obj.get("content") or "").strip()
            body_type = str(body_obj.get("contentType") or "").strip().lower()
            body_text = _strip_html(body_content) if body_type == "html" else body_content

            sender = ""
            try:
                sender = str(((m.get("from") or {}).get("emailAddress") or {}).get("address") or "").strip()
            except Exception:
                sender = ""

            haystack = f"{subject}\n{preview}\n{body_text}".lower()
            if tokens and not any(t in haystack for t in tokens):
                continue

            extractor = None
            if settings.OUTLOOK_LLM_FILTER:
                extractor = classify_feedback_email(subject, sender, preview, body_text)
                if not extractor.get("is_feedback"):
                    continue
                text = str(extractor.get("feedback_text") or "").strip()
            else:
                text = (body_text or preview).strip()

            if subject and text and not text.startswith("Subject:"):
                text = f"Subject: {subject}\n\n{text}".strip()
            if not text:
                continue

            ts = None
            try:
                ts = _parse_iso(str(m.get("receivedDateTime") or ""))
            except Exception:
                ts = None

            items.append(
                to_feedback_item(
                    source="outlook",
                    source_id=_scoped_source_id(identity_email, message_id),
                    text=text,
                    author=sender or None,
                    timestamp=ts,
                    metadata={
                        "subject": subject,
                        "query": query_text,
                        "conversation_id": m.get("conversationId"),
                        "internet_message_id": m.get("internetMessageId"),
                        "feedback_category": (extractor or {}).get("category"),
                        "feedback_filter_reason": (extractor or {}).get("reason"),
                        "feedback_filter_confidence": (extractor or {}).get("confidence"),
                        "feedback_filter_mode": (extractor or {}).get("mode"),
                        "feedback_source_actor": (extractor or {}).get("source_actor"),
                        "integration_email": (identity_email or "").strip().lower() or None,
                    },
                )
            )
            fetched += 1
            if fetched >= max_items:
                break

        next_url = data.get("@odata.nextLink")

    if items:
        write_raw(Path("storage/raw") / f"outlook_{datetime.utcnow().isoformat()}.jsonl", items)
        insert_feedback(items)

    return items
