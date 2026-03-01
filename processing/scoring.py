from __future__ import annotations
import math
from datetime import datetime
from typing import Optional


def compute_scores(cluster_size: int, max_size: int, mean_timestamp: Optional[datetime], llm_score: float) -> float:
    if max_size <= 0:
        freq_score = 0.0
    else:
        freq_score = cluster_size / max_size

    recency_score = 0.0
    if mean_timestamp:
        now = datetime.utcnow().timestamp()
        half_life = 30 * 24 * 3600
        age = max(0.0, now - mean_timestamp.timestamp())
        recency_score = math.exp(-math.log(2) * age / half_life)

    llm_score_norm = max(0.0, min(1.0, llm_score / 10.0))
    return 0.6 * llm_score_norm + 0.3 * freq_score + 0.1 * recency_score
