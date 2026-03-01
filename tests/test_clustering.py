from processing.clustering import cluster_embeddings


def test_cluster_embeddings_basic():
    embeddings = [[1,0,0],[1,0,0],[0,1,0],[0,1,0],[0,1,0]]
    result = cluster_embeddings(embeddings, min_cluster_size=2)
    assert "clusters" in result


def test_cluster_embeddings_single_point_fallback():
    embeddings = [[1.0, 0.0, 0.0]]
    result = cluster_embeddings(embeddings, min_cluster_size=2)
    assert result["clusters"] == {0: [0]}
