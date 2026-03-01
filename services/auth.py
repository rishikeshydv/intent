from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import Header, HTTPException
from config import settings


def require_api_key(x_api_key: Optional[str] = Header(default=None)):
    if settings.API_KEY and x_api_key != settings.API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")


def normalize_email(email: str) -> str:
    return str(email or "").strip().lower()


def _pbkdf2(password: str, salt: bytes, iterations: int = 210_000) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    iterations = 210_000
    dk = _pbkdf2(password, salt=salt, iterations=iterations)
    return "pbkdf2_sha256${}${}${}".format(
        iterations,
        base64.urlsafe_b64encode(salt).decode("utf-8"),
        base64.urlsafe_b64encode(dk).decode("utf-8"),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iterations_s, salt_b64, digest_b64 = str(encoded or "").split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iterations_s)
        salt = base64.urlsafe_b64decode(salt_b64.encode("utf-8"))
        expected = base64.urlsafe_b64decode(digest_b64.encode("utf-8"))
        got = _pbkdf2(password, salt=salt, iterations=iterations)
        return hmac.compare_digest(got, expected)
    except Exception:
        return False


def issue_session_token() -> str:
    return secrets.token_urlsafe(48)


def hash_session_token(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def _extract_bearer_token(authorization: Optional[str]) -> str:
    raw = str(authorization or "").strip()
    if not raw:
        return ""
    parts = raw.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return ""


def require_user_session(
    authorization: Optional[str] = Header(default=None),
    x_intent_session: Optional[str] = Header(default=None),
):
    token = (x_intent_session or "").strip() or _extract_bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="auth_required")
    token_hash = hash_session_token(token)
    from storage.db import get_app_user_session_by_token_hash, touch_app_user_session

    sess = get_app_user_session_by_token_hash(token_hash)
    if not sess:
        raise HTTPException(status_code=401, detail="invalid_session")
    if sess.get("revoked_at"):
        raise HTTPException(status_code=401, detail="session_revoked")
    exp = sess.get("expires_at")
    now = datetime.now(timezone.utc)
    if not exp:
        raise HTTPException(status_code=401, detail="invalid_session")
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp <= now:
        raise HTTPException(status_code=401, detail="session_expired")
    try:
        touch_app_user_session(sess["id"])
    except Exception:
        pass
    return {
        "session_id": sess["id"],
        "user_id": sess["user_id"],
        "email": sess["email"],
        "name": sess.get("name"),
        "status": sess.get("status") or "pending",
        "approved_at": sess.get("approved_at"),
        "approval_source": sess.get("approval_source"),
        "expires_at": exp,
        "remember": bool(sess.get("remember")),
    }
