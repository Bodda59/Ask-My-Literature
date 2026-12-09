from uuid import uuid4

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from qdrant_client import QdrantClient

from app.config import Settings
from app.models import Chat, ChatPaper, Paper
from app.services.retrieval_service import NoReadyPapersError, RetrievalService
from app.services.vectorstore import VectorStoreService


class FixedEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        if "attention" in text.lower():
            return [0.0, 1.0] + [0.0] * 1022
        return [1.0, 0.0] + [0.0] * 1022


def create_ready_paper(paper_id: str, filename: str) -> Paper:
    return Paper(
        id=paper_id,
        filename=filename,
        original_path=f"/unused/{filename}",
        file_type="pdf",
        sha256=paper_id.replace("-", "")[:32].ljust(64, "0"),
        status="ready",
    )


def create_chunk(paper: Paper, index: int, text: str) -> Document:
    return Document(
        page_content=text,
        metadata={
            "paper_id": paper.id,
            "paper_title": paper.filename.removesuffix(".pdf"),
            "filename": paper.filename,
            "chunk_index": index,
            "section_path": "1 Introduction",
            "page_numbers": [index + 1],
            "chunk_type": "text",
        },
    )


def setup_vectorstore(tmp_path, embedding):
    settings = Settings(
        _env_file=None,
        qdrant_collection="retrieval_test",
        qdrant_path=tmp_path / "vectors",
    )
    client = QdrantClient(":memory:")
    vectors = VectorStoreService(settings, embedding, client, "local")
    vectors.ensure_collection()
    return settings, client, vectors


def test_two_chats_only_retrieve_their_ready_assigned_papers(db_session, tmp_path):
    embedding = FixedEmbeddings()
    settings, client, vectors = setup_vectorstore(tmp_path, embedding)
    chat_a, chat_b = Chat(title="Attention"), Chat(title="Other topic")
    paper_a = create_ready_paper(str(uuid4()), "attention.pdf")
    paper_b = create_ready_paper(str(uuid4()), "other.pdf")
    db_session.add_all([chat_a, chat_b, paper_a, paper_b])
    db_session.flush()
    db_session.add_all(
        [
            ChatPaper(chat_id=chat_a.id, paper_id=paper_a.id),
            ChatPaper(chat_id=chat_b.id, paper_id=paper_b.id),
        ]
    )
    db_session.commit()
    vectors.add_chunks(
        [
            create_chunk(paper_a, 0, "Attention mechanisms connect distant words."),
            create_chunk(paper_b, 0, "This unrelated passage discusses garden soil."),
        ]
    )

    search = RetrievalService(db_session, vectors)
    results_a = search.search(chat_a.id, "attention mechanisms", 6).results
    results_b = search.search(chat_b.id, "garden soil", 6).results

    assert len(results_a) == len(results_b) == 1
    assert results_a[0].paper_id == paper_a.id
    assert results_b[0].paper_id == paper_b.id
    assert results_a[0].text.startswith("Attention mechanisms")
    assert results_b[0].text.startswith("This unrelated")
    assert client.count(collection_name=settings.qdrant_collection, exact=True).count == 2
    client.close()


def test_unassign_removes_paper_from_search_but_not_library(db_session, tmp_path):
    embedding = FixedEmbeddings()
    _settings, client, vectors = setup_vectorstore(tmp_path, embedding)
    chat = Chat(title="Two sources")
    paper_a = create_ready_paper(str(uuid4()), "attention.pdf")
    paper_b = create_ready_paper(str(uuid4()), "other.pdf")
    db_session.add_all([chat, paper_a, paper_b])
    db_session.flush()
    db_session.add_all(
        [
            ChatPaper(chat_id=chat.id, paper_id=paper_a.id),
            ChatPaper(chat_id=chat.id, paper_id=paper_b.id),
        ]
    )
    db_session.commit()
    vectors.add_chunks(
        [
            create_chunk(paper_a, 0, "Attention mechanisms connect distant words."),
            create_chunk(paper_b, 0, "This unrelated passage discusses garden soil."),
        ]
    )
    search = RetrievalService(db_session, vectors)
    assert {chunk.paper_id for chunk in search.search(chat.id, "garden soil", 6).results} == {
        paper_a.id,
        paper_b.id,
    }

    db_session.delete(db_session.get(ChatPaper, (chat.id, paper_a.id)))
    db_session.commit()
    results = search.search(chat.id, "garden soil", 6).results

    assert results
    assert {chunk.paper_id for chunk in results} == {paper_b.id}
    assert db_session.get(Paper, paper_a.id) is not None
    assert client.count(collection_name=vectors.collection, exact=True).count == 2
    client.close()


def test_chat_without_ready_papers_returns_search_error(db_session, tmp_path):
    embedding = FixedEmbeddings()
    _settings, client, vectors = setup_vectorstore(tmp_path, embedding)
    chat = Chat(title="Still processing")
    paper = create_ready_paper(str(uuid4()), "queued.pdf")
    paper.status = "processing"
    db_session.add_all([chat, paper])
    db_session.flush()
    db_session.add(ChatPaper(chat_id=chat.id, paper_id=paper.id))
    db_session.commit()

    try:
        RetrievalService(db_session, vectors).search(chat.id, "any question", 6)
    except NoReadyPapersError as error:
        assert "no ready papers" in str(error)
    else:
        raise AssertionError("Expected a no-ready-papers error")
    client.close()
