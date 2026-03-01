from __future__ import annotations

import pytest

from config import settings
from services import admission


def test_get_user_admission_approved_when_allowlisted_and_active(monkeypatch):
    monkeypatch.setattr(settings, "RUN_ACCESS_ALLOWLIST_EMAILS", "a@example.com,b@example.com")
    monkeypatch.setattr(
        admission,
        "sync_user_approval_from_allowlist",
        lambda email: {"email": email, "status": "active", "approval_source": "allowlist"},
    )

    out = admission.get_user_admission("a@example.com")

    assert out["approved"] is True
    assert out["allowlisted"] is True
    assert out["reason"] == "approved"


def test_get_user_admission_pending_when_not_allowlisted(monkeypatch):
    monkeypatch.setattr(settings, "RUN_ACCESS_ALLOWLIST_EMAILS", "approved@example.com")
    monkeypatch.setattr(
        admission,
        "sync_user_approval_from_allowlist",
        lambda email: {"email": email, "status": "pending"},
    )

    out = admission.get_user_admission("random@example.com")

    assert out["approved"] is False
    assert out["reason"] == "not_allowlisted"


def test_get_user_admission_redacts_sensitive_user_fields(monkeypatch):
    monkeypatch.setattr(settings, "RUN_ACCESS_ALLOWLIST_EMAILS", "random@example.com")
    monkeypatch.setattr(
        admission,
        "sync_user_approval_from_allowlist",
        lambda email: {
            "id": "u1",
            "email": email,
            "name": "R",
            "status": "pending",
            "password_hash": "should-not-leak",
            "created_at": None,
            "updated_at": None,
        },
    )

    out = admission.get_user_admission("random@example.com")

    assert "password_hash" not in (out.get("user") or {})
    assert out["user"]["email"] == "random@example.com"


def test_global_run_cap_enforced(monkeypatch):
    monkeypatch.setattr(settings, "GLOBAL_AGENT_RUNS_PER_DAY", 3)
    monkeypatch.setattr(
        admission,
        "get_global_run_cap_snapshot",
        lambda: {"cap": 3, "used": 3, "since": None, "remaining": 0},
    )

    with pytest.raises(admission.AdmissionError) as exc:
        admission.ensure_global_run_cap_available()

    assert exc.value.code == "global_run_cap_exceeded"
    assert exc.value.status_code == 429
