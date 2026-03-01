from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from config import settings
from services.auth import normalize_email


@dataclass
class AdmissionError(Exception):
    status_code: int
    detail: str
    code: str
    data: Optional[dict] = None

    def __str__(self) -> str:
        return self.detail


def allowlist_emails() -> set[str]:
    raw = str(getattr(settings, "RUN_ACCESS_ALLOWLIST_EMAILS", "") or "")
    return {normalize_email(x) for x in raw.split(",") if normalize_email(x)}


def is_email_allowlisted(email: str) -> bool:
    return normalize_email(email) in allowlist_emails()


def sync_user_approval_from_allowlist(email: str) -> Optional[dict]:
    from storage.db import get_app_user_by_email, set_app_user_status

    norm = normalize_email(email)
    if not norm:
        return None
    user = get_app_user_by_email(norm)
    if not user:
        return None
    allowlisted = is_email_allowlisted(norm)
    desired_status = "active" if allowlisted else "pending"
    current_status = str(user.get("status") or "pending").strip().lower()
    current_source = str(user.get("approval_source") or "")
    desired_source = "allowlist" if allowlisted else None
    if current_status != desired_status or (allowlisted and current_source != "allowlist"):
        updated = set_app_user_status(norm, desired_status, approval_source=desired_source)
        if updated:
            return updated
    return user


def get_user_admission(email: str) -> dict:
    norm = normalize_email(email)
    allowlisted = is_email_allowlisted(norm)
    user = sync_user_approval_from_allowlist(norm)
    user_public = None
    if isinstance(user, dict):
        user_public = {
            "id": user.get("id"),
            "email": user.get("email"),
            "name": user.get("name"),
            "status": user.get("status") or "pending",
            "approved_at": user.get("approved_at"),
            "approval_source": user.get("approval_source"),
            "created_at": user.get("created_at"),
            "updated_at": user.get("updated_at"),
        }
    status = str((user or {}).get("status") or "pending").strip().lower() if user else "missing"
    approved = bool(user) and allowlisted and (status == "active")
    if not allowlist_emails():
        reason = "allowlist_empty"
    elif not user:
        reason = "no_account"
    elif not allowlisted:
        reason = "not_allowlisted"
    elif status != "active":
        reason = f"user_status_{status}"
    else:
        reason = "approved"
    return {
        "email": norm,
        "user": user_public,
        "status": status,
        "allowlisted": allowlisted,
        "approved": approved,
        "reason": reason,
    }


def ensure_user_can_run_agent(email: str) -> dict:
    adm = get_user_admission(email)
    if adm["approved"]:
        return adm
    if adm["reason"] == "allowlist_empty":
        raise AdmissionError(
            status_code=403,
            code="allowlist_not_configured",
            detail="Agent runs are disabled until a run allowlist is configured.",
            data=adm,
        )
    raise AdmissionError(
        status_code=403,
        code="account_pending_approval",
        detail="Your account is pending approval. You can sign in, but agent runs are restricted.",
        data=adm,
    )


def ensure_user_can_use_autopilot(email: str) -> dict:
    adm = get_user_admission(email)
    if adm["approved"]:
        return adm
    if adm["reason"] == "allowlist_empty":
        raise AdmissionError(
            status_code=403,
            code="autopilot_allowlist_not_configured",
            detail="Autopilot is disabled until a run allowlist is configured.",
            data=adm,
        )
    raise AdmissionError(
        status_code=403,
        code="autopilot_not_approved",
        detail="Autopilot is only available for approved accounts.",
        data=adm,
    )


def utc_day_start(now: Optional[datetime] = None) -> datetime:
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return now_utc.replace(hour=0, minute=0, second=0, microsecond=0)


def get_global_run_cap_snapshot() -> dict:
    from storage.db import count_agent_runs_created_since

    cap = int(getattr(settings, "GLOBAL_AGENT_RUNS_PER_DAY", 0) or 0)
    since = utc_day_start()
    used = count_agent_runs_created_since(since)
    return {"cap": cap, "used": used, "since": since, "remaining": (cap - used) if cap > 0 else None}


def ensure_global_run_cap_available() -> dict:
    snap = get_global_run_cap_snapshot()
    cap = int(snap["cap"] or 0)
    used = int(snap["used"] or 0)
    if cap > 0 and used >= cap:
        raise AdmissionError(
            status_code=429,
            code="global_run_cap_exceeded",
            detail="Global daily agent run cap reached. Try again later.",
            data=snap,
        )
    return snap
