from __future__ import annotations

from datetime import datetime, timezone, timedelta
from pathlib import Path
import base64
import re
import json as _json
from typing import Any, Optional

from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

from config import settings
from ingestion.common import to_feedback_item, write_raw
from ingestion.email_feedback_classifier import classify_feedback_email
from storage.db import insert_feedback


SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def _load_creds(token_path: Path) -> Credentials:
    if not token_path.exists():
        raise RuntimeError(
            f"Gmail token not found at {token_path}. Connect first via /connect/gmail/start."
        )
    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json())
    if not creds or not creds.valid:
        raise RuntimeError("Gmail credentials are invalid. Reconnect Gmail.")
    return creds


def _gmail_client(token_path: Path):
    creds = _load_creds(token_path)
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _b64url_decode(data: str) -> str:
    if not data:
        return ""
    raw = base64.urlsafe_b64decode(data.encode("utf-8"))
    try:
        return raw.decode("utf-8", errors="replace")
    except Exception:
        return str(raw)


def _header(headers: list[dict], name: str) -> str:
    target = name.lower()
    for h in headers or []:
        if (h.get("name") or "").lower() == target:
            return (h.get("value") or "").strip()
    return ""


def _extract_text(payload: dict) -> str:
    if not payload:
        return ""

    mime = (payload.get("mimeType") or "").lower()
    body = payload.get("body") or {}
    data = body.get("data")

    if mime == "text/plain" and data:
        return _b64url_decode(data).strip()

    # Recurse into parts
    parts = payload.get("parts") or []
    for p in parts:
        txt = _extract_text(p)
        if txt:
            return txt

    # Fallback: if we only have HTML, strip tags crudely (keep it dependency-free).
    if mime == "text/html" and data:
        html = _b64url_decode(data)
        html = re.sub(r"(?is)<(script|style).*?>.*?</\\1>", " ", html)
        html = re.sub(r"(?is)<br\\s*/?>", "\n", html)
        html = re.sub(r"(?is)</p\\s*>", "\n", html)
        text = re.sub(r"(?is)<.*?>", " ", html)
        return re.sub(r"[ \\t]+", " ", text).strip()

    return ""


def _parse_internal_date_ms(msg: dict) -> Optional[datetime]:
    val = msg.get("internalDate")
    if not val:
        return None
    try:
        ms = int(val)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)

def _parse_iso(dt: str) -> datetime:
    # Accept "Z" and naive timestamps; treat naive as UTC.
    s = (dt or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    parsed = datetime.fromisoformat(s)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _default_query() -> str:
    return (settings.GMAIL_FEEDBACK_QUERY or "").strip()


def _default_keyword_query() -> str:
    return (getattr(settings, "GMAIL_FEEDBACK_KEYWORD_QUERY", "") or "").strip()


def _append_after_clause(query: str, after_ts: int) -> str:
    q = (query or "").strip()
    return (q + f" after:{int(after_ts)}").strip() if q else f"after:{int(after_ts)}"


def _query_lanes(query: str) -> list[tuple[str, str]]:
    q = (query or "").strip()
    if q:
        return [("custom", q)]
    broad = _default_query()
    keyword = _default_keyword_query()
    if not bool(getattr(settings, "GMAIL_MULTI_LANE_QUERY_ENABLED", True)):
        return [("default", broad or keyword)]
    lanes: list[tuple[str, str]] = []
    seen: set[str] = set()
    for label, lane_q in [("broad", broad), ("keywords", keyword)]:
        lane_q = (lane_q or "").strip()
        if not lane_q:
            continue
        if lane_q in seen:
            continue
        seen.add(lane_q)
        lanes.append((label, lane_q))
    if not lanes:
        lanes.append(("default", "newer_than:3d"))
    return lanes


def _list_message_ids_for_query(svc, query: str, max_ids: int) -> tuple[list[str], int]:
    if max_ids <= 0:
        return [], 0
    ids: list[str] = []
    matched = 0
    page_token = None
    while True:
        remaining = max(0, max_ids - len(ids))
        if remaining <= 0:
            break
        resp = (
            svc.users()
            .messages()
            .list(userId=settings.GMAIL_USER, q=query or None, maxResults=min(500, remaining), pageToken=page_token)
            .execute()
        )
        msgs = resp.get("messages") or []
        matched += len(msgs)
        if not msgs:
            break
        for m in msgs:
            msg_id = (m or {}).get("id")
            if msg_id:
                ids.append(str(msg_id))
            if len(ids) >= max_ids:
                break
        if len(ids) >= max_ids:
            break
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return ids, matched


def _scoped_source_id(identity_email: Optional[str], message_id: str) -> str:
    base = (message_id or "").strip()
    if not base:
        return base
    if not identity_email:
        return base
    return f"{identity_email.strip().lower()}::{base}"


def ingest_gmail(
    token_path: str,
    query: str = "",
    since: Optional[str] = None,
    max_items: int = 200,
    identity_email: Optional[str] = None,
    diagnostics: Optional[dict[str, Any]] = None,
) -> list[dict]:
    """
    Ingest emails as feedback items using Gmail search syntax.

    Examples:
    - query="label:feedback newer_than:30d"
    - query="from:support@yourcompany.com subject:feedback"
    """
    svc = _gmail_client(Path(token_path))

    query_input = (query or "").strip()

    # Hard safety limit: only scan the last N days, regardless of user-provided since/query.
    lookback_days = max(0, int(getattr(settings, "GMAIL_MAX_LOOKBACK_DAYS", 3)))
    lookback_start = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    if since:
        dt = _parse_iso(since)
        if dt < lookback_start:
            dt = lookback_start
    else:
        dt = lookback_start

    # Gmail supports `after:<unix_seconds>`.
    after_ts = int(dt.timestamp())
    lanes = _query_lanes(query_input)
    lane_queries: list[tuple[str, str]] = [(label, _append_after_clause(lane_q, after_ts)) for label, lane_q in lanes]

    raw_fetch_cap = max(
        max_items,
        min(
            int(getattr(settings, "GMAIL_QUERY_RAW_FETCH_MAX", 800) or 800),
            max_items * max(1, int(getattr(settings, "GMAIL_QUERY_RAW_FETCH_MULTIPLIER", 4) or 4)),
        ),
    )

    items: list[dict] = []
    fetched = 0
    fetched_full_messages = 0
    classifier_rejected_count = 0
    empty_text_skipped_count = 0

    lane_match_counts: dict[str, int] = {}
    lane_unique_counts: dict[str, int] = {}
    unique_msg_ids: list[str] = []
    seen_msg_ids: set[str] = set()
    for label, lane_q in lane_queries:
        remaining = max(0, raw_fetch_cap - len(unique_msg_ids))
        if remaining <= 0:
            lane_match_counts[label] = 0
            lane_unique_counts[label] = 0
            continue
        lane_ids, lane_matched = _list_message_ids_for_query(svc, lane_q, remaining)
        lane_match_counts[label] = lane_matched
        before = len(unique_msg_ids)
        for msg_id in lane_ids:
            if msg_id in seen_msg_ids:
                continue
            seen_msg_ids.add(msg_id)
            unique_msg_ids.append(msg_id)
            if len(unique_msg_ids) >= raw_fetch_cap:
                break
        lane_unique_counts[label] = max(0, len(unique_msg_ids) - before)

    for msg_id in unique_msg_ids:
        if fetched >= max_items:
            break
        full = (
            svc.users()
            .messages()
            .get(userId=settings.GMAIL_USER, id=msg_id, format="full")
            .execute()
        )
        fetched_full_messages += 1
        payload = full.get("payload") or {}
        headers = payload.get("headers") or []

        subject = _header(headers, "Subject")
        from_ = _header(headers, "From")
        to_ = _header(headers, "To")
        snippet = (full.get("snippet") or "").strip()
        ts = _parse_internal_date_ms(full)

        body_text = _extract_text(payload).strip()
        extractor = None
        if settings.GMAIL_LLM_FILTER:
            extractor = classify_feedback_email(subject, from_, snippet, body_text)
            if not extractor.get("is_feedback"):
                classifier_rejected_count += 1
                continue
            text = extractor.get("feedback_text") or ""
        else:
            text = body_text or snippet

        if subject and text and not text.startswith("Subject:"):
            text = f"Subject: {subject}\n\n{text}".strip()

        if not text:
            empty_text_skipped_count += 1
            continue

        items.append(
            to_feedback_item(
                source="gmail",
                source_id=_scoped_source_id(identity_email, msg_id),
                text=text,
                author=from_ or None,
                timestamp=ts,
                metadata={
                    "to": to_,
                    "subject": subject,
                    "thread_id": full.get("threadId"),
                    "label_ids": full.get("labelIds") or [],
                    "query": query_input or "(default feedback query)",
                    "query_mode": "multi_lane" if len(lane_queries) > 1 else "single",
                    "query_lanes": [{"label": label, "query": lane_q} for label, lane_q in lane_queries],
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

    if items:
        write_raw(Path("storage/raw") / f"gmail_{datetime.utcnow().isoformat()}.jsonl", items)
        insert_feedback(items)

    if diagnostics is not None:
        diagnostics.clear()
        diagnostics.update(
            {
                "query_mode": "multi_lane" if len(lane_queries) > 1 else "single",
                "query_input": query_input or "(default feedback query)",
                "lane_count": len(lane_queries),
                "lanes": [{"label": label, "query": lane_q} for label, lane_q in lane_queries],
                "lane_match_counts": lane_match_counts,
                "lane_unique_counts": lane_unique_counts,
                "raw_fetch_cap": raw_fetch_cap,
                "unique_message_ids": len(unique_msg_ids),
                "fetched_full_messages": fetched_full_messages,
                "classifier_rejected_count": classifier_rejected_count,
                "empty_text_skipped_count": empty_text_skipped_count,
                "accepted_feedback_count": len(items),
                "since_after_ts": after_ts,
            }
        )

    return items
