from __future__ import annotations
import json
from pathlib import Path
from uuid import UUID, uuid5
from typing import Optional, Any, Dict


_FEEDBACK_ID_NAMESPACE = UUID("7f9a5fe0-0b19-4b29-a7b8-4cc8a9c9b3d2")


def to_feedback_item(
    source: str,
    source_id: str,
    text: str,
    author: Optional[str],
    timestamp,
    metadata: Optional[Dict[str, Any]],
):
    # Deterministic ID so re-ingesting the same source_id doesn't create duplicates.
    # (source, source_id) is the stable external identity.
    stable_id = str(uuid5(_FEEDBACK_ID_NAMESPACE, f"{source}:{source_id}"))
    return {
        "id": stable_id,
        "source": source,
        "source_id": source_id,
        "text": text.strip(),
        "author": author,
        "timestamp": timestamp,
        "metadata": metadata or {},
    }


def write_raw(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, default=str) + "\n")
