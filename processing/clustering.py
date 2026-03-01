from __future__ import annotations
import hdbscan
from services.vectorstore import normalize_embeddings


def cluster_embeddings(embeddings: list[list[float]], min_cluster_size: int = 5) -> dict:
    if not embeddings:
        return {"labels": [], "clusters": {}}

    n = len(embeddings)
    # HDBSCAN relies on k-NN internals and can throw when n is tiny (e.g., 1 point) or
    # when min_cluster_size > n. For our product workflow, we prefer a graceful
    # fallback that still produces a proposal.
    if n < 2 or n < max(2, int(min_cluster_size or 2)):
        return {"labels": [0] * n, "clusters": {0: list(range(n))}}

    normed = normalize_embeddings(embeddings)
    clusterer = hdbscan.HDBSCAN(min_cluster_size=min_cluster_size, metric="euclidean")
    try:
        labels = clusterer.fit_predict(normed)
    except Exception:
        # Fallback: treat everything as a single cluster rather than failing the run.
        return {"labels": [0] * n, "clusters": {0: list(range(n))}}

    clusters = {}
    for idx, label in enumerate(labels):
        if label == -1:
            continue
        clusters.setdefault(label, []).append(idx)

    return {"labels": labels, "clusters": clusters}
