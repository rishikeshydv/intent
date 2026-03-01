from __future__ import annotations

import hashlib
import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

from config import settings
from ingestion.gmail import ingest_gmail
from ingestion.outlook import ingest_outlook
from services.admission import AdmissionError, ensure_global_run_cap_available, ensure_user_can_use_autopilot
from services.agent_runner import run_agent_flow
from services.security_policy import load_policy
from storage.db import (
    append_agent_log,
    append_autopilot_event,
    create_agent_run,
    get_autopilot_profile,
    get_integration,
    get_running_agent_run_id_for_email,
    has_running_agent_run_for_email,
    list_due_autopilot_profiles,
    reap_stale_running_agent_runs_for_email,
    touch_autopilot_check,
    update_integration_sync,
    upsert_autopilot_profile,
)


_STOP = threading.Event()
_THREAD: Optional[threading.Thread] = None


def _event(email: str, level: str, event_type: str, message: str, data: Optional[dict] = None) -> None:
    try:
        append_autopilot_event(email, level, event_type, message, data or {})
    except Exception:
        # Keep autopilot loop resilient even if event persistence fails.
        pass


def normalize_autopilot_mode(v: Optional[str]) -> str:
    s = str(v or "scheduled").strip().lower()
    if s in {"scheduled", "event_driven"}:
        return s
    return "scheduled"


def normalize_email_provider(v: Optional[str]) -> str:
    s = str(v or "auto").strip().lower()
    if s in {"auto", "gmail", "outlook"}:
        return s
    return "auto"


def _safe_iso(dt) -> Optional[str]:
    if not dt:
        return None
    try:
        if getattr(dt, "tzinfo", None) is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return None


def _select_provider(email: str, preferred: str) -> tuple[str, Optional[dict]]:
    pref = normalize_email_provider(preferred)
    gm = get_integration("gmail", email)
    ol = get_integration("outlook", email)
    if pref == "gmail":
        return ("gmail", gm) if gm else ("", None)
    if pref == "outlook":
        return ("outlook", ol) if ol else ("", None)
    if gm:
        return "gmail", gm
    if ol:
        return "outlook", ol
    return "", None


def _digest_ids(ids: list[str]) -> str:
    payload = "|".join(ids[:500]).encode("utf-8", errors="ignore")
    return hashlib.sha1(payload).hexdigest()


def _prefetch_feedback(profile: dict) -> tuple[str, list[dict], str, dict]:
    email = str(profile.get("email") or "").strip().lower()
    provider, integ = _select_provider(email, str(profile.get("email_provider") or "auto"))
    if not provider or not integ:
        _event(email, "warn", "no_provider", "No connected email provider available", {"preferred_provider": profile.get("email_provider") or "auto"})
        raise RuntimeError("No connected email provider available for autopilot.")
    token_path = str(integ.get("token_path") or "").strip()
    if not token_path:
        _event(email, "error", "missing_token", f"{provider.title()} integration token is missing", {"provider": provider})
        raise RuntimeError(f"{provider} integration token is missing.")

    since = _safe_iso(profile.get("last_checked_at"))
    query = str(profile.get("query") or "")
    max_items = int(profile.get("max_items") or 200)
    _event(
        email,
        "info",
        "check_started",
        f"Checking {provider.title()} for new feedback",
        {
            "provider": provider,
            "query": query or "(default feedback query)",
            "since": since or "(not set)",
            "max_items": max_items,
        },
    )
    diagnostics: dict[str, Any] = {}
    if provider == "gmail":
        items = ingest_gmail(
            token_path,
            query=query,
            since=since,
            max_items=max_items,
            identity_email=email,
            diagnostics=diagnostics,
        )
        update_integration_sync("gmail", email, datetime.now(timezone.utc), metadata={"last_ingested": len(items)})
    else:
        items = ingest_outlook(token_path, query=query, since=since, max_items=max_items, identity_email=email)
        update_integration_sync("outlook", email, datetime.now(timezone.utc), metadata={"last_ingested": len(items)})
    return provider, items, query, diagnostics


def _spawn_autopilot_run(
    profile: dict,
    provider: str,
    items: list[dict],
    query_diagnostics: Optional[dict],
    query_used: str,
    trigger_reason: str,
) -> str:
    email = str(profile.get("email") or "").strip().lower()
    security_mode = str(profile.get("security_mode") or "").strip() or None
    analyze_params = profile.get("analyze_params") or {"min_cluster_size": 2}
    if not isinstance(analyze_params, dict):
        analyze_params = {"min_cluster_size": 2}

    policy = load_policy(email=email, requested_mode=security_mode)
    run_id = create_agent_run(
        status="running",
        input_payload={
            "email": email,
            "email_provider": provider,
            "security_mode": policy.mode,
            "policy_snapshot": policy.snapshot(),
            "query": query_used or "",
            "since": _safe_iso(profile.get("last_checked_at")),
            "max_items": int(profile.get("max_items") or 200),
            "analyze_params": analyze_params,
            "trigger_type": "autopilot",
            "trigger_reason": trigger_reason,
            "fresh_feedback_count_hint": len(items),
            "autopilot": {
                "mode": normalize_autopilot_mode(profile.get("mode")),
                "interval_minutes": int(profile.get("interval_minutes") or 30),
                "min_new_feedback": int(profile.get("min_new_feedback") or 1),
            },
        },
    )
    append_agent_log(run_id, "info", "Queued agent run", {"trigger_type": "autopilot"})
    _event(
        email,
        "info",
        "run_queued",
        "Queued agent run from autopilot",
        {
            "run_id": run_id,
            "provider": provider,
            "fresh_feedback_count": len(items),
            "trigger_reason": trigger_reason,
        },
    )

    def _bg():
        run_agent_flow(
            agent_run_id=run_id,
            email=email,
            email_provider=provider,
            security_mode=policy.mode,
            query=query_used or "",
            since=_safe_iso(profile.get("last_checked_at")),
            max_items=int(profile.get("max_items") or 200),
            analyze_params=analyze_params,
            prefetched_items=items,
            prefetched_provider=provider,
            prefetched_diagnostics=query_diagnostics if isinstance(query_diagnostics, dict) else None,
        )

    threading.Thread(target=_bg, daemon=True).start()
    return run_id


def _process_profile(profile: dict, *, source: str = "scheduler", force_check: bool = False) -> dict:
    email = str(profile.get("email") or "").strip().lower()
    interval_minutes = max(1, int(profile.get("interval_minutes") or 30))
    if not email:
        return {"triggered": False, "reason": "missing_email"}
    if not force_check and not bool(profile.get("enabled", False)):
        _event(email, "info", "check_skipped", "Autopilot disabled; skipped scheduled check", {"source": source})
        return {"triggered": False, "reason": "disabled"}
    try:
        ensure_user_can_use_autopilot(email)
    except AdmissionError as e:
        _event(
            email,
            "warn",
            "check_skipped",
            "Skipped because account is not approved for autopilot",
            {
                "source": source,
                "skip_reason": "autopilot_not_approved",
                "admission_code": e.code,
            },
        )
        touch_autopilot_check(
            email,
            interval_minutes=interval_minutes,
            mark_checked=False,
            last_error=None,
            metadata={"skip_reason": "autopilot_not_approved", "admission_code": e.code},
        )
        return {"triggered": False, "reason": "autopilot_not_approved"}

    recovered_stale_run_ids = reap_stale_running_agent_runs_for_email(email)
    if recovered_stale_run_ids:
        _event(
            email,
            "warn",
            "stale_runs_recovered",
            "Recovered stale in-progress run(s)",
            {
                "source": source,
                "count": len(recovered_stale_run_ids),
                "run_ids": recovered_stale_run_ids,
                "stale_timeout_minutes": int(getattr(settings, "AGENT_RUN_STALE_MINUTES", 120) or 120),
            },
        )

    if has_running_agent_run_for_email(email):
        running_run_id = get_running_agent_run_id_for_email(email)
        _event(
            email,
            "info",
            "check_skipped",
            "Skipped because an agent run is already in progress",
            {"source": source, "skip_reason": "agent_run_already_running", "run_id": running_run_id},
        )
        touch_autopilot_check(
            email,
            interval_minutes=interval_minutes,
            mark_checked=False,
            last_error=None,
            metadata={"skip_reason": "agent_run_already_running", "run_id": running_run_id},
        )
        return {"triggered": False, "reason": "agent_run_already_running", "run_id": running_run_id}

    provider, items, query_used, query_diag = _prefetch_feedback(profile)
    ids = [str(i.get("id")) for i in items if i.get("id")]
    signature = _digest_ids(ids)

    prev_ids_raw = profile.get("last_seen_feedback_ids") or []
    prev_ids = [str(x) for x in prev_ids_raw if str(x or "").strip()]
    prev_set = set(prev_ids)
    new_items = [i for i in items if str(i.get("id") or "") and str(i.get("id")) not in prev_set]
    new_ids = [str(i.get("id")) for i in new_items if i.get("id")]
    fetched_count = len(items)
    previously_seen_count = max(0, len(ids) - len(new_ids))

    min_new_feedback = max(1, int(profile.get("min_new_feedback") or 1))
    mode = normalize_autopilot_mode(profile.get("mode"))

    triggered = False
    run_id = None
    if new_ids and len(new_ids) >= min_new_feedback:
        try:
            ensure_global_run_cap_available()
        except AdmissionError as e:
            _event(
                email,
                "warn",
                "check_skipped",
                "Skipped because global daily run cap was reached",
                {
                    "source": source,
                    "skip_reason": "global_run_cap_exceeded",
                    "cap": (e.data or {}).get("cap"),
                    "used": (e.data or {}).get("used"),
                },
            )
            touch_autopilot_check(
                email,
                interval_minutes=interval_minutes,
                mark_checked=False,
                last_error=None,
                metadata={"skip_reason": "global_run_cap_exceeded", "cap": (e.data or {}).get("cap"), "used": (e.data or {}).get("used")},
            )
            return {
                "triggered": False,
                "reason": "global_run_cap_exceeded",
                "provider": provider,
                "fetched_count": fetched_count,
                "previously_seen_count": previously_seen_count,
                "new_feedback_count": len(new_ids),
                "threshold": min_new_feedback,
                "source": source,
            }
        trigger_reason = f"{len(new_ids)} new feedback email(s) detected via {provider} ({mode})"
        run_id = _spawn_autopilot_run(profile, provider, new_items, query_diag, query_used, trigger_reason)
        triggered = True
        _event(
            email,
            "info",
            "threshold_met",
            "New feedback crossed trigger threshold",
            {
                "provider": provider,
                "fetched_count": fetched_count,
                "previously_seen_count": previously_seen_count,
                "new_feedback_count": len(new_ids),
                "threshold": min_new_feedback,
                "run_id": run_id,
                "source": source,
                "query_diagnostics": query_diag if provider == "gmail" else None,
            },
        )
    else:
        if not new_ids:
            _event(
                email,
                "info",
                "no_new_feedback",
                "No new feedback after dedupe",
                {
                    "provider": provider,
                    "fetched_count": fetched_count,
                    "previously_seen_count": previously_seen_count,
                    "new_feedback_count": 0,
                    "threshold": min_new_feedback,
                    "source": source,
                    "query_diagnostics": query_diag if provider == "gmail" else None,
                },
            )
        else:
            _event(
                email,
                "info",
                "threshold_not_met",
                "New feedback detected but threshold not met",
                {
                    "provider": provider,
                    "fetched_count": fetched_count,
                    "previously_seen_count": previously_seen_count,
                    "new_feedback_count": len(new_ids),
                    "threshold": min_new_feedback,
                    "source": source,
                    "query_diagnostics": query_diag if provider == "gmail" else None,
                },
            )

    meta = {
        "provider": provider,
        "fetched_count": fetched_count,
        "previously_seen_count": previously_seen_count,
        "new_count": len(new_ids),
        "last_run_id": run_id,
        "triggered": triggered,
        "source": source,
        "query_diagnostics": query_diag if provider == "gmail" else None,
    }
    if get_autopilot_profile(email):
        touch_autopilot_check(
            email,
            interval_minutes=interval_minutes,
            last_error=None,
            last_seen_feedback_ids=ids[:500],
            last_seen_signature=signature,
            last_triggered=triggered,
            metadata=meta,
        )
    return {
        "triggered": triggered,
        "run_id": run_id,
        "provider": provider,
        "fetched_count": fetched_count,
        "previously_seen_count": previously_seen_count,
        "new_feedback_count": len(new_ids),
        "threshold": min_new_feedback,
        "source": source,
        "query_diagnostics": query_diag if provider == "gmail" else None,
    }


def _loop() -> None:
    poll_seconds = max(5, int(getattr(settings, "AUTOPILOT_SCHEDULER_POLL_SECONDS", 30) or 30))
    while not _STOP.is_set():
        try:
            due = list_due_autopilot_profiles(limit=max(1, int(getattr(settings, "AUTOPILOT_MAX_DUE_PER_TICK", 10) or 10)))
            for profile in due:
                if _STOP.is_set():
                    break
                try:
                    _process_profile(profile, source="scheduler", force_check=False)
                except Exception as e:
                    _event(
                        str(profile.get("email") or "").strip().lower(),
                        "error",
                        "check_failed",
                        "Autopilot check failed",
                        {"error": str(e), "source": "scheduler"},
                    )
                    try:
                        touch_autopilot_check(
                            str(profile.get("email") or "").strip().lower(),
                            interval_minutes=max(1, int(profile.get("interval_minutes") or 30)),
                            mark_checked=False,
                            last_error=str(e),
                            metadata={"triggered": False},
                        )
                    except Exception:
                        pass
        except Exception:
            # Keep scheduler alive on transient DB/provider errors.
            pass
        _STOP.wait(poll_seconds)


def start_scheduler() -> None:
    global _THREAD
    if not bool(getattr(settings, "AUTOPILOT_SCHEDULER_ENABLED", True)):
        return
    if _THREAD and _THREAD.is_alive():
        return
    _STOP.clear()
    _THREAD = threading.Thread(target=_loop, daemon=True, name="intent-autopilot-scheduler")
    _THREAD.start()


def stop_scheduler() -> None:
    _STOP.set()


def run_check_now(email: str) -> dict:
    norm_email = str(email or "").strip().lower()
    if not norm_email:
        raise RuntimeError("Email is required.")
    profile = get_autopilot_profile(norm_email)
    if not profile:
        profile = upsert_autopilot_profile(
            norm_email,
            enabled=False,
            mode="scheduled",
            interval_minutes=30,
            min_new_feedback=1,
            email_provider="auto",
            max_items=200,
            query="",
            security_mode=None,
            analyze_params={"min_cluster_size": 2},
            metadata={"created_via": "check_now"},
        )
    _event(norm_email, "info", "manual_check_requested", "Manual autopilot check requested", {"source": "dashboard_check_now"})
    try:
        result = _process_profile(profile, source="manual", force_check=True)
        _event(
            norm_email,
            "info",
            "manual_check_completed",
            "Manual autopilot check completed",
            {
                "triggered": bool(result.get("triggered")),
                "run_id": result.get("run_id"),
                "provider": result.get("provider"),
                "new_feedback_count": result.get("new_feedback_count"),
                "threshold": result.get("threshold"),
            },
        )
        return result
    except Exception as e:
        _event(norm_email, "error", "manual_check_failed", "Manual autopilot check failed", {"error": str(e)})
        raise
