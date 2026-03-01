from __future__ import annotations

"""
One-time Gmail OAuth bootstrap (local/dev).

This creates a token JSON file you can later reference from an integration record.

Env:
- GMAIL_OAUTH_CLIENT_SECRET_JSON=/path/to/client_secret.json
- GMAIL_TOKEN_JSON=storage/raw/gmail_token.json   (optional)
"""

import json
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

from config import settings


SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def main() -> int:
    if not settings.GMAIL_OAUTH_CLIENT_SECRET_JSON:
        raise SystemExit("GMAIL_OAUTH_CLIENT_SECRET_JSON not set.")

    flow = InstalledAppFlow.from_client_secrets_file(
        settings.GMAIL_OAUTH_CLIENT_SECRET_JSON, SCOPES
    )
    creds = flow.run_local_server(port=0)

    token_path = Path(settings.GMAIL_TOKEN_JSON)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json())
    print(f"Wrote token: {token_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

