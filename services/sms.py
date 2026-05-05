from __future__ import annotations

import requests
from config import settings


def _send_twilio(body: str) -> bool:
    sid = (getattr(settings, "TWILIO_ACCOUNT_SID", None) or "").strip()
    token = (getattr(settings, "TWILIO_AUTH_TOKEN", None) or "").strip()
    from_number = (getattr(settings, "TWILIO_FROM_NUMBER", None) or "").strip()
    to_numbers_raw = (getattr(settings, "TWILIO_TO_NUMBERS", None) or "").strip()

    if not (sid and token and from_number and to_numbers_raw):
        return False

    to_numbers = [n.strip() for n in to_numbers_raw.split(",") if n.strip()]
    if not to_numbers:
        return False

    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    all_ok = True
    for to in to_numbers:
        try:
            resp = requests.post(
                url,
                auth=(sid, token),
                data={"From": from_number, "To": to, "Body": body},
                timeout=10,
            )
            resp.raise_for_status()
        except Exception:
            all_ok = False
    return all_ok


def _send_ntfy(body: str) -> bool:
    topic = (getattr(settings, "NTFY_TOPIC", None) or "").strip()
    if not topic:
        return False

    base = (getattr(settings, "NTFY_URL", None) or "https://ntfy.sh").rstrip("/")
    try:
        resp = requests.post(
            f"{base}/{topic}",
            headers={"Title": "Intent: Code Ready"},
            data=body.encode("utf-8"),
            timeout=10,
        )
        resp.raise_for_status()
        return True
    except Exception:
        return False


def notify(body: str) -> bool:
    """
    Send a notification via Twilio SMS and/or ntfy.sh, whichever is configured.
    Errors are swallowed so a notification failure never blocks an agent run.
    """
    if not getattr(settings, "SMS_NOTIFY_ENABLED", True):
        return False

    twilio_ok = _send_twilio(body)
    ntfy_ok = _send_ntfy(body)
    return twilio_ok or ntfy_ok


# Backward-compatible alias
send_sms = notify
