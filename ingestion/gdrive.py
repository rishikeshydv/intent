from __future__ import annotations
from datetime import datetime
from pathlib import Path
from typing import Optional
from google.oauth2 import service_account
from googleapiclient.discovery import build

from config import settings
from ingestion.common import to_feedback_item, write_raw
from storage.db import insert_feedback


SCOPES = ["https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/documents.readonly"]


def _get_clients():
    if not settings.GDRIVE_SERVICE_ACCOUNT_JSON:
        raise RuntimeError("GDRIVE_SERVICE_ACCOUNT_JSON not set")
    creds = service_account.Credentials.from_service_account_file(settings.GDRIVE_SERVICE_ACCOUNT_JSON, scopes=SCOPES)
    drive = build("drive", "v3", credentials=creds)
    docs = build("docs", "v1", credentials=creds)
    return drive, docs


def _doc_text(docs, doc_id: str) -> str:
    doc = docs.documents().get(documentId=doc_id).execute()
    content = []
    for elem in doc.get("body", {}).get("content", []):
        for run in elem.get("paragraph", {}).get("elements", []):
            text_run = run.get("textRun")
            if text_run:
                content.append(text_run.get("content", ""))
    return "".join(content).strip()


def ingest_gdrive(folder_id: str, since: Optional[str] = None) -> list[dict]:
    drive, docs = _get_clients()

    q_parts = [f"'{folder_id}' in parents", "mimeType='application/vnd.google-apps.document'", "trashed=false"]
    if since:
        q_parts.append(f"modifiedTime >= '{since}T00:00:00' ")
    q = " and ".join(q_parts)

    items = []
    page_token = None
    while True:
        resp = drive.files().list(q=q, fields="nextPageToken, files(id, name, modifiedTime)", pageToken=page_token).execute()
        for f in resp.get("files", []):
            text = _doc_text(docs, f["id"])
            if not text:
                continue
            timestamp = datetime.fromisoformat(f["modifiedTime"].replace("Z", "+00:00"))
            items.append(
                to_feedback_item(
                    source="gdrive",
                    source_id=f["id"],
                    text=text,
                    author=None,
                    timestamp=timestamp,
                    metadata={"name": f["name"]},
                )
            )
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    if items:
        write_raw(Path("storage/raw") / f"gdrive_{datetime.utcnow().isoformat()}.jsonl", items)
        insert_feedback(items)
    return items
