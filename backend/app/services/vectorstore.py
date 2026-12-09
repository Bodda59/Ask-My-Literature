import logging
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import httpx
from langchain_core.documents import Document
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import ApiException
from qdrant_client.http.models import Distance, VectorParams

from app.config import Settings
from app.services.embeddings import BgeM3Embeddings

logger = logging.getLogger(__name__)
VECTOR_SIZE = 1024
SCROLL_BATCH_SIZE = 512


class VectorStoreUnavailableError(RuntimeError):
    pass


class VectorStoreService:
    def __init__(
        self,
        settings: Settings,
        embeddings: BgeM3Embeddings,
        client: QdrantClient | None,
        mode: str,
        unavailable_reason: str | None = None,
    ) -> None:
        self.settings = settings
        self.embeddings = embeddings
        self.client = client
        self.mode = mode
        self.collection = settings.qdrant_collection
        self.unavailable_reason = unavailable_reason
        self._vector_store = (
            QdrantVectorStore(
                client=client,
                collection_name=self.collection,
                embedding=embeddings,
                content_payload_key="text",
                metadata_payload_key="metadata",
                validate_embeddings=False,
                validate_collection_config=False,
            )
            if client is not None
            else None
        )

    @property
    def available(self) -> bool:
        return self.client is not None and self._vector_store is not None

    def _require_available(self) -> tuple[QdrantClient, QdrantVectorStore]:
        if self.client is None or self._vector_store is None:
            detail = self.unavailable_reason or "Qdrant is not connected"
            raise VectorStoreUnavailableError(
                f"Vector search is temporarily unavailable: {detail}"
            )
        return self.client, self._vector_store

    def _translate_connection_error(self, error: Exception) -> VectorStoreUnavailableError:
        self.unavailable_reason = str(error)
        return VectorStoreUnavailableError(
            "Vector search is temporarily unavailable because Qdrant could not be reached"
        )

    def ensure_collection(self) -> None:
        client, _ = self._require_available()
        if not client.collection_exists(self.collection):
            client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
            )
        if self.mode == "remote":
            for field_name in ("paper_id", "chunk_type"):
                client.create_payload_index(
                    collection_name=self.collection,
                    field_name=field_name,
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )

    def add_chunks(self, documents: list[Document]) -> None:
        client, _ = self._require_available()
        for offset in range(0, len(documents), self.settings.embedding_batch_size):
            batch = documents[offset : offset + self.settings.embedding_batch_size]
            texts = [document.page_content for document in batch]
            vectors = self.embeddings.embed_documents(texts)
            points = [
                _make_point(document, vector)
                for document, vector in zip(batch, vectors, strict=True)
            ]
            try:
                client.upsert(collection_name=self.collection, points=points, wait=True)
            except (httpx.TransportError, ApiException) as error:
                raise self._translate_connection_error(error) from error

    def delete_paper_vectors(self, paper_id: str) -> None:
        client, _ = self._require_available()
        try:
            client.delete(
                collection_name=self.collection,
                points_selector=models.FilterSelector(
                    filter=models.Filter(
                        must=[
                            models.FieldCondition(
                                key="paper_id", match=models.MatchValue(value=paper_id)
                            )
                        ]
                    )
                ),
                wait=True,
            )
        except (httpx.TransportError, ApiException) as error:
            raise self._translate_connection_error(error) from error

    def search(
        self, query: str, paper_ids: list[str], top_k: int
    ) -> list[tuple[Document, float]]:
        _, vector_store = self._require_available()
        if not paper_ids:
            return []
        paper_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="paper_id", match=models.MatchAny(any=paper_ids)
                )
            ]
        )
        try:
            results = vector_store.similarity_search_with_score(
                query, k=top_k, filter=paper_filter
            )
        except (httpx.TransportError, ApiException) as error:
            raise self._translate_connection_error(error) from error
        return sorted(results, key=lambda result: result[1], reverse=True)

    def list_paper_chunks(
        self, paper_id: str, offset: int = 0, limit: int = 50
    ) -> list[dict[str, Any]]:
        client, _ = self._require_available()
        paper_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="paper_id", match=models.MatchValue(value=paper_id)
                )
            ]
        )
        records: list[models.Record] = []
        cursor: int | str | None = None
        try:
            while True:
                batch, cursor = client.scroll(
                    collection_name=self.collection,
                    scroll_filter=paper_filter,
                    limit=SCROLL_BATCH_SIZE,
                    offset=cursor,
                    with_payload=True,
                    with_vectors=False,
                )
                records.extend(batch)
                if cursor is None:
                    break
        except (httpx.TransportError, ApiException) as error:
            raise self._translate_connection_error(error) from error
        records.sort(key=lambda record: (record.payload or {}).get("chunk_index", -1))
        return [
            {
                **(record.payload or {}),
                "id": str(record.id),
            }
            for record in records[offset : offset + limit]
        ]

    def inspect_paper(self, paper_id: str, sample_size: int = 3) -> dict[str, Any]:
        client, _ = self._require_available()
        paper_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="paper_id", match=models.MatchValue(value=paper_id)
                )
            ]
        )
        try:
            count = client.count(
                collection_name=self.collection,
                count_filter=paper_filter,
                exact=True,
            ).count
            records, _ = client.scroll(
                collection_name=self.collection,
                scroll_filter=paper_filter,
                limit=sample_size,
                with_payload=True,
                with_vectors=True,
            )
        except (httpx.TransportError, ApiException) as error:
            raise self._translate_connection_error(error) from error
        first = records[0] if records else None
        vector = first.vector if first else None
        if isinstance(vector, dict):
            vector = next(iter(vector.values()), [])
        return {
            "paper_id": paper_id,
            "vector_store": self.mode,
            "collection": self.collection,
            "chunk_count": count,
            "sample_payload": first.payload if first else None,
            "vector_dimensions": len(vector) if vector else 0,
        }


def _make_point(document: Document, vector: list[float]) -> models.PointStruct:
    metadata = dict(document.metadata)
    paper_id = str(metadata["paper_id"])
    chunk_index = int(metadata["chunk_index"])
    point_id = str(uuid5(UUID(paper_id), str(chunk_index)))
    metadata["chunk_id"] = point_id
    return models.PointStruct(
        id=point_id,
        vector=vector,
        payload={
            **metadata,
            "text": document.page_content,
            "metadata": metadata,
        },
    )


def create_vector_store(
    settings: Settings, embeddings: BgeM3Embeddings
) -> VectorStoreService:
    mode = "remote" if settings.qdrant_url else "local"
    client: QdrantClient | None = None
    try:
        if settings.qdrant_url:
            client = QdrantClient(url=settings.qdrant_url, timeout=2)
            client.get_collections()
        else:
            local_path = Path(settings.qdrant_path)
            local_path.mkdir(parents=True, exist_ok=True)
            client = QdrantClient(path=str(local_path))
        store = VectorStoreService(settings, embeddings, client, mode)
        store.ensure_collection()
        return store
    except Exception as error:
        if client is not None:
            client.close()
        logger.exception("Qdrant is unavailable; vector operations will return HTTP 503")
        return VectorStoreService(
            settings,
            embeddings,
            client=None,
            mode=mode,
            unavailable_reason=str(error),
        )
