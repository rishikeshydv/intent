from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from config import settings
from storage.db import (
    append_security_audit_event,
    get_security_profile,
)

MODE0 = "mode0"  # no code access
MODE1 = "mode1"  # read-only repo + patch proposal
MODE2 = "mode2"  # PR mode with explicit per-run confirmation
_ALLOWED_MODES = {MODE0, MODE1, MODE2}

_ACTIONS_BY_MODE = {
    MODE0: {"decision_pack"},
    MODE1: {"decision_pack", "repo_read", "patch_generate"},
    MODE2: {"decision_pack", "repo_read", "patch_generate", "pr_prepare", "pr_create"},
}


@dataclass
class SecurityPolicy:
    email: str
    mode: str

    def snapshot(self) -> dict:
        return {
            "email": self.email,
            "mode": self.mode,
            "actions": sorted(_ACTIONS_BY_MODE.get(self.mode, set())),
            "pr_requires_confirmation": self.mode == MODE2,
        }


def normalize_mode(mode: Optional[str]) -> str:
    m = str(mode or "").strip().lower()
    if m in _ALLOWED_MODES:
        return m
    default_mode = str(getattr(settings, "DEFAULT_SECURITY_MODE", MODE2) or MODE2).strip().lower()
    if default_mode in _ALLOWED_MODES:
        return default_mode
    return MODE2


def load_policy(email: str, requested_mode: Optional[str] = None) -> SecurityPolicy:
    # Explicit per-run override wins (but still normalized).
    if requested_mode:
        return SecurityPolicy(email=email, mode=normalize_mode(requested_mode))

    prof = get_security_profile(email)
    if prof and prof.get("mode"):
        return SecurityPolicy(email=email, mode=normalize_mode(str(prof.get("mode"))))

    return SecurityPolicy(email=email, mode=normalize_mode(None))


def is_action_allowed(policy: SecurityPolicy, action: str) -> bool:
    return action in _ACTIONS_BY_MODE.get(policy.mode, set())


def enforce(policy: SecurityPolicy, action: str, run_id: Optional[str] = None, details: Optional[Dict] = None) -> None:
    ok = is_action_allowed(policy, action)
    append_security_audit_event(
        action=action,
        outcome="allow" if ok else "deny",
        email=policy.email,
        run_id=run_id,
        details={"mode": policy.mode, **(details or {})},
    )
    if not ok:
        if policy.mode == MODE0:
            raise PermissionError("Security mode 0 does not allow codebase access. This run produces Decision Pack only.")
        if policy.mode == MODE1:
            raise PermissionError("Security mode 1 is read-only. PR creation is disabled.")
        raise PermissionError(f"Action '{action}' is not allowed in {policy.mode}.")
