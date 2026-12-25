"""kb_search не отдаёт находки DefectDojo: они только для AppSec."""

import pytest
from qdrant_client import QdrantClient, models

from kb import config, retriever


@pytest.fixture
def base():
    """Qdrant в памяти: по одной записи на источник, векторы одинаковые."""
    qdrant = QdrantClient(":memory:")
    qdrant.create_collection(
        "test",
        vectors_config={
            config.DENSE_VECTOR: models.VectorParams(size=2, distance=models.Distance.COSINE)
        },
    )
    qdrant.upsert("test", [
        models.PointStruct(
            id=i, vector={config.DENSE_VECTOR: [1.0, 0.0]},
            payload={"source": source, "space": "s"},
        )
        for i, source in enumerate(("confluence", "jira", "dojo"))
    ])
    return qdrant


def sources(qdrant, source, space=None):
    points = qdrant.query_points(
        "test", query=[1.0, 0.0], using=config.DENSE_VECTOR,
        query_filter=retriever._build_filter(source, space),
    ).points
    return {p.payload["source"] for p in points}


def test_filter_never_returns_dojo(base):
    assert sources(base, None) == {"confluence"}
    assert sources(base, None, "s") == {"confluence"}
    assert sources(base, "confluence") == {"confluence"}
    assert sources(base, "jira") == {"jira"}  # как раньше: по явной просьбе
    assert sources(base, "dojo") == set()


def test_search_refuses_dojo(monkeypatch):
    monkeypatch.setattr(retriever, "client", lambda: pytest.fail("до базы дойти не должно"))
    monkeypatch.setattr(retriever, "collection_ready", lambda: True)
    with pytest.raises(retriever.SearchError, match="недоступен"):
        retriever.search("уязвимости", source="dojo")
