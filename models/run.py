from __future__ import annotations
from pydantic import BaseModel
from typing import Any
from datetime import datetime


class AnalysisRun(BaseModel):
    id: str
    created_at: datetime
    params: dict[str, Any]
    status: str
