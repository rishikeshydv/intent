from __future__ import annotations
from pydantic import BaseModel
from datetime import datetime
from typing import Any, Optional


class FeedbackItemInput(BaseModel):
    source: str
    source_id: str
    text: str
    author: Optional[str] = None
    timestamp: Optional[datetime] = None
    metadata: Optional[dict[str, Any]] = None


class FeedbackItem(FeedbackItemInput):
    id: str
