from __future__ import annotations
from datetime import datetime
from pathlib import Path
from slack_sdk import WebClient
from typing import Optional

from config import settings
from ingestion.common import to_feedback_item, write_raw
from storage.db import insert_feedback


def _channels_by_name(client: WebClient) -> dict[str, str]:
    channels = {}
    cursor = None
    while True:
        resp = client.conversations_list(types="public_channel,private_channel", cursor=cursor)
        for ch in resp.get("channels", []):
            channels["#" + ch["name"]] = ch["id"]
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    return channels


def ingest_slack(channels: list[str], since: Optional[str] = None) -> list[dict]:
    if not settings.SLACK_BOT_TOKEN:
        raise RuntimeError("SLACK_BOT_TOKEN not set")

    client = WebClient(token=settings.SLACK_BOT_TOKEN)
    name_map = _channels_by_name(client)

    items = []
    for ch in channels:
        channel_id = name_map.get(ch, ch)
        cursor = None
        while True:
            resp = client.conversations_history(channel=channel_id, cursor=cursor, limit=200)
            for msg in resp.get("messages", []):
                ts = msg.get("ts")
                if ts:
                    timestamp = datetime.fromtimestamp(float(ts))
                    if since and timestamp < datetime.fromisoformat(since):
                        continue
                else:
                    timestamp = None
                text = msg.get("text", "").strip()
                if not text:
                    continue
                items.append(
                    to_feedback_item(
                        source="slack",
                        source_id=msg.get("client_msg_id") or msg.get("ts"),
                        text=text,
                        author=msg.get("user"),
                        timestamp=timestamp,
                        metadata={"channel": ch},
                    )
                )
            cursor = resp.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break

    if items:
        write_raw(Path("storage/raw") / f"slack_{datetime.utcnow().isoformat()}.jsonl", items)
        insert_feedback(items)
    return items
