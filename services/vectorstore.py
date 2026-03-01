from __future__ import annotations
import numpy as np


def normalize_embeddings(embeddings: list[list[float]]) -> list[list[float]]:
    arr = np.array(embeddings, dtype=float)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    normed = arr / norms
    return normed.tolist()
