import pytest

from app.config import Settings
from app.services.vectorstore import (
    VectorStoreUnavailableError,
    create_vector_store,
)


class UnusedEmbeddings:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise AssertionError("Embedding should not be called while Qdrant is offline")


class OfflineQdrantClient:
    def __init__(self, *, url: str, timeout: int) -> None:
        assert url == "http://127.0.0.1:1"
        assert timeout == 2

    def get_collections(self) -> None:
        raise ConnectionError("connection refused")

    def close(self) -> None:
        pass


def test_unreachable_remote_qdrant_does_not_prevent_app_store_creation(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        "app.services.vectorstore.QdrantClient", OfflineQdrantClient
    )
    settings = Settings(
        _env_file=None,
        qdrant_url="http://127.0.0.1:1",
        qdrant_path=tmp_path / "vectors",
    )

    store = create_vector_store(settings, UnusedEmbeddings())  # type: ignore[arg-type]

    assert store.mode == "remote"
    assert not store.available
    with pytest.raises(VectorStoreUnavailableError, match="connection refused"):
        store.search("query", ["paper-id"], 6)
