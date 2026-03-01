from __future__ import annotations
from pydantic import BaseModel


class FeatureEvidence(BaseModel):
    feedback_id: str
    source: str
    snippet: str


class FeatureProposal(BaseModel):
    id: str
    title: str
    rationale: str
    tasks: list[str]
    score: float
    evidence: list[FeatureEvidence]
