"""Tests for the trend-detection clustering (pure numpy)."""

from app.services.clustering import cluster_embeddings, cosine_similarity


def vec(*values):
    return list(values)


class TestCosineSimilarity:
    def test_identical_vectors(self):
        import numpy as np
        a = np.array([1.0, 2.0, 3.0])
        assert cosine_similarity(a, a) == 1.0

    def test_orthogonal_vectors(self):
        import numpy as np
        assert cosine_similarity(np.array([1.0, 0.0]), np.array([0.0, 1.0])) == 0.0

    def test_zero_vector_is_zero_not_nan(self):
        import numpy as np
        assert cosine_similarity(np.zeros(3), np.array([1.0, 2.0, 3.0])) == 0.0


class TestClusterEmbeddings:
    def test_obvious_two_clusters(self):
        vectors = [
            vec(1.0, 0.0, 0.0), vec(0.99, 0.01, 0.0), vec(0.98, 0.02, 0.0),
            vec(0.0, 1.0, 0.0), vec(0.01, 0.99, 0.0), vec(0.02, 0.98, 0.0),
        ]
        clusters = cluster_embeddings(vectors, threshold=0.9, min_size=3)
        assert len(clusters) == 2
        assert sorted(clusters[0]) in ([0, 1, 2], [3, 4, 5])

    def test_min_size_filters_small_clusters(self):
        vectors = [
            vec(1.0, 0.0), vec(0.99, 0.01), vec(0.98, 0.02),  # size 3
            vec(0.0, 1.0),                                     # size 1
        ]
        clusters = cluster_embeddings(vectors, threshold=0.9, min_size=3)
        assert len(clusters) == 1
        assert 3 not in clusters[0]

    def test_all_dissimilar_yields_nothing(self):
        vectors = [vec(1.0, 0.0, 0.0), vec(0.0, 1.0, 0.0), vec(0.0, 0.0, 1.0)]
        assert cluster_embeddings(vectors, threshold=0.9, min_size=2) == []

    def test_largest_cluster_first(self):
        vectors = (
            [vec(1.0, 0.0)] * 5      # cluster of 5
            + [vec(0.0, 1.0)] * 3    # cluster of 3
        )
        clusters = cluster_embeddings(vectors, threshold=0.95, min_size=3)
        assert [len(c) for c in clusters] == [5, 3]

    def test_empty_input(self):
        assert cluster_embeddings([]) == []

    def test_threshold_one_requires_identical(self):
        vectors = [vec(1.0, 0.0), vec(1.0, 0.0), vec(0.999, 0.001)]
        clusters = cluster_embeddings(vectors, threshold=1.0, min_size=2)
        assert clusters and sorted(clusters[0]) == [0, 1]
