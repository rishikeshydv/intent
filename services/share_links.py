from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List
from urllib.parse import quote

from config import settings
from storage.db import (
    get_agent_run,
    get_latest_agent_artifact,
    get_latest_agent_artifact_like,
)

_EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.IGNORECASE)
_GH_URL_RE = re.compile(r"https?://github\.com/[\w.-]+/[\w.-]+", re.IGNORECASE)
_GH_PAT_RE = re.compile(r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})")


def _clean_text(value: Any, max_len: int = 500) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    s = _EMAIL_RE.sub("[email]", s)
    s = _GH_URL_RE.sub("https://github.com/[repo]", s)
    s = _GH_PAT_RE.sub("[secret]", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_len:
        s = s[:max_len].rstrip() + "..."
    return s


def _clean_list(values: Any, max_items: int = 8, max_len: int = 220) -> List[str]:
    out: List[str] = []
    if not isinstance(values, list):
        return out
    for v in values[:max_items]:
        t = _clean_text(v, max_len=max_len)
        if t:
            out.append(t)
    return out


def _anon_repo(repo_full: Any) -> str:
    raw = str(repo_full or "").strip().lower()
    if not raw:
        return ""
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
    return f"repo-{digest}"


def ui_share_url(token: str) -> str:
    base = str(getattr(settings, "UI_BASE_URL", "http://localhost:3000") or "http://localhost:3000").rstrip("/")
    return f"{base}/share/{token}"


def build_invite_mailto(teammate_email: str, share_url: str, title: str = "Intent run review", note: str = "") -> str:
    teammate = (teammate_email or "").strip()
    subj = (title or "Intent run review").strip()
    body_lines = [
        "Can you review this Intent build output?",
        "",
        share_url,
    ]
    n = (note or "").strip()
    if n:
        body_lines.extend(["", n])
    body = "\n".join(body_lines)
    return f"mailto:{quote(teammate)}?subject={quote(subj)}&body={quote(body)}"


def build_run_share_snapshot(agent_run_id: str) -> Dict[str, Any]:
    run = get_agent_run(agent_run_id) or {}
    output = run.get("output") if isinstance(run.get("output"), dict) else {}
    top = output.get("top_feature") if isinstance(output.get("top_feature"), dict) else {}
    judge = top.get("judge") if isinstance(top.get("judge"), dict) else {}

    review_art = get_latest_agent_artifact(agent_run_id, "review_pack") or {}
    review_payload = review_art.get("payload") if isinstance(review_art.get("payload"), dict) else {}

    verify_art = get_latest_agent_artifact_like(agent_run_id, "verification_attempt_%") or {}
    verify_payload = verify_art.get("payload") if isinstance(verify_art.get("payload"), dict) else {}

    patch_art = get_latest_agent_artifact(agent_run_id, "patch") or {}
    patch_payload = patch_art.get("payload") if isinstance(patch_art.get("payload"), dict) else {}
    patch_files = patch_payload.get("files") if isinstance(patch_payload.get("files"), list) else []

    h2t = review_payload.get("how_to_test") if isinstance(review_payload.get("how_to_test"), dict) else {}
    h2t_cmds = h2t.get("commands") if isinstance(h2t.get("commands"), list) else []

    snapshot: Dict[str, Any] = {
        "build_id": str(agent_run_id)[:8],
        "created_at": run.get("created_at"),
        "status": run.get("status") or "unknown",
        "security_mode": str((run.get("input") or {}).get("security_mode") or (output.get("security_mode") or "mode2")),
        "repo": _anon_repo(output.get("repo")),
        "feature": {
            "title": _clean_text(top.get("title"), max_len=180) or "Feature proposal",
            "rationale": _clean_text(top.get("rationale"), max_len=420),
            "score": top.get("score"),
            "judge_why": _clean_text(judge.get("why"), max_len=420),
            "judge_confidence": judge.get("confidence"),
        },
        "review": {
            "summary": _clean_text(review_payload.get("summary"), max_len=600),
            "what_changed": _clean_list(review_payload.get("what_changed"), max_items=10, max_len=220),
            "how_to_test": {
                "commands": [
                    {
                        "cmd": _clean_text(c.get("cmd"), max_len=180),
                        "why": _clean_text(c.get("why"), max_len=180),
                        "expected": _clean_text(c.get("expected"), max_len=180),
                    }
                    for c in h2t_cmds[:6]
                    if isinstance(c, dict)
                ],
                "manual_steps": _clean_list(h2t.get("manual_steps"), max_items=8, max_len=220),
                "notes": _clean_list(h2t.get("notes"), max_items=8, max_len=220),
            },
        },
        "verification": {
            "ok": bool(verify_payload.get("ok")),
            "summary": _clean_text(verify_payload.get("summary"), max_len=280),
        },
        "patch": {
            "files_changed": len(patch_files),
        },
        "pr_url": _clean_text(output.get("pr_url"), max_len=300),
    }
    return snapshot
