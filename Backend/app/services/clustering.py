"""
Embedding clustering for trend detection — pure numpy, fully unit-testable.

Greedy centroid clustering: each vector joins the first cluster whose
centroid is within the cosine-similarity threshold, else starts a new one.
Good enough for daily trend detection over a few hundred articles.
"""

import numpy as np

DEFAULT_THRESHOLD = 0.85


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)


def cluster_embeddings(
    vectors: list,
    threshold: float = DEFAULT_THRESHOLD,
    min_size: int = 3,
) -> list[list[int]]:
    """
    Group vectors into clusters of similar embeddings.

    Args:
        vectors:   list of embedding vectors (lists or ndarrays)
        threshold: cosine similarity required to join a cluster
        min_size:  clusters smaller than this are dropped

    Returns:
        list of clusters, each a list of indexes into `vectors`,
        largest cluster first.
    """
    if not vectors:
        return []

    arrays = [np.asarray(v, dtype=np.float64) for v in vectors]

    clusters: list[list[int]] = []
    centroids: list[np.ndarray] = []

    for idx, vec in enumerate(arrays):
        placed = False
        for c_idx, centroid in enumerate(centroids):
            if cosine_similarity(vec, centroid) >= threshold:
                clusters[c_idx].append(idx)
                # Incrementally update the centroid
                n = len(clusters[c_idx])
                centroids[c_idx] = centroid + (vec - centroid) / n
                placed = True
                break
        if not placed:
            clusters.append([idx])
            centroids.append(vec.copy())

    kept = [c for c in clusters if len(c) >= min_size]
    kept.sort(key=len, reverse=True)
    return kept
