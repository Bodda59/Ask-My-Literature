from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from qdrant_client import QdrantClient

from app.config import Settings
from app.database import get_db
from app.models import Chat, ChatPaper, Paper
from app.routers.chats import router as chats_router
from app.services.vectorstore import VectorStoreService


class FixedEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0] + [0.0] * 1023


def create_client(db_session, vectors):
    application = FastAPI()
    application.state.vectors = vectors
    application.include_router(chats_router)
    application.dependency_overrides[get_db] = lambda: db_session
    return TestClient(application)


def test_search_api_rejects_empty_query_and_chat_without_ready_papers(db_session):
    chat = Chat(id=str(uuid4()), title="Empty sources")
    db_session.add(chat)
    db_session.commit()
    client = create_client(db_session, vectors=object())

    empty_response = client.post(
        f"/api/chats/{chat.id}/search",
        json={"query": "   "},
    )
    no_papers_response = client.post(
        f"/api/chats/{chat.id}/search",
        json={"query": "methodology"},
    )

    assert empty_response.status_code == 422
    assert "Query must not be empty" in empty_response.text
    assert no_papers_response.status_code == 400
    assert "no ready papers" in no_papers_response.json()["detail"]


def test_search_api_returns_503_when_qdrant_is_unavailable(db_session, tmp_path):
    chat = Chat(id=str(uuid4()), title="Sources offline")
    paper = Paper(
        id=str(uuid4()),
        filename="paper.pdf",
        original_path="/unused/paper.pdf",
        file_type="pdf",
        sha256="e" * 64,
        status="ready",
    )
    db_session.add_all([chat, paper])
    db_session.flush()
    db_session.add(ChatPaper(chat_id=chat.id, paper_id=paper.id))
    db_session.commit()
    unavailable_vectors = VectorStoreService(
        settings=Settings(_env_file=None, qdrant_path=tmp_path / "vectors"),
        embeddings=object(),  # type: ignore[arg-type]
        client=None,
        mode="remote",
        unavailable_reason="connection refused",
    )
    response = create_client(db_session, unavailable_vectors).post(
        f"/api/chats/{chat.id}/search",
        json={"query": "methods"},
    )

    assert response.status_code == 503
    assert "Vector database is unavailable" in response.json()["detail"]


def test_search_api_includes_highlights_and_groups_results_by_paper(
    db_session, tmp_path
):
    chat = Chat(id=str(uuid4()), title="Positioned search")
    paper = Paper(
        id=str(uuid4()),
        filename="positioned.pdf",
        original_path=str(tmp_path / "positioned.pdf"),
        file_type="pdf",
        title="Positioned paper",
        sha256="f" * 64,
        status="ready",
    )
    db_session.add_all([chat, paper])
    db_session.flush()
    db_session.add(ChatPaper(chat_id=chat.id, paper_id=paper.id))
    db_session.commit()
    settings = Settings(
        _env_file=None,
        qdrant_path=tmp_path / "vectors",
        qdrant_collection="search_api_test",
    )
    qdrant = QdrantClient(":memory:")
    vectors = VectorStoreService(settings, FixedEmbeddings(), qdrant, "local")
    vectors.ensure_collection()
    vectors.add_chunks(
        [
            Document(
                page_content="The source passage explains the method.",
                metadata={
                    "paper_id": paper.id,
                    "paper_title": paper.title,
                    "filename": paper.filename,
                    "chunk_index": 0,
                    "section_path": "2 Methods",
                    "page_numbers": [2],
                    "chunk_type": "text",
                    "schema_version": 2,
                    "highlights": [
                        {
                            "page": 2,
                            "x": 0.1,
                            "y": 0.2,
                            "w": 0.4,
                            "h": 0.1,
                            "l": 10.0,
                            "t": 160.0,
                            "r": 50.0,
                            "b": 140.0,
                            "coord_origin": "BOTTOMLEFT",
                            "source_boxes": [
                                {
                                    "l": 10.0,
                                    "t": 160.0,
                                    "r": 50.0,
                                    "b": 140.0,
                                    "coord_origin": "BOTTOMLEFT",
                                }
                            ],
                        }
                    ],
                },
            )
        ]
    )

    response = create_client(db_session, vectors).post(
        f"/api/chats/{chat.id}/search",
        json={"query": "method", "top_k": 3},
    )

    assert response.status_code == 200
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["paper_id"] == paper.id
    assert result["results"][0]["chunk_id"]
    assert result["results"][0]["file_url"] == f"/api/papers/{paper.id}/file"
    assert result["results"][0]["highlights"][0]["page"] == 2
    assert result["papers"] == [
        {
            "paper_id": paper.id,
            "title": "Positioned paper",
            "best_score": result["results"][0]["score"],
            "result_count": 1,
            "chunk_ids": [result["results"][0]["chunk_id"]],
        }
    ]
    qdrant.close()
