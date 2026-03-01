from typing import Optional

from services.llm import generate_features


def propose_feature(summary: str, repo_grounding: Optional[dict] = None) -> dict:
    return generate_features(summary, repo_grounding=repo_grounding)
