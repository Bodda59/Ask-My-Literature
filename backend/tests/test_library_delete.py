from uuid import uuid4

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from qdrant_client import QdrantClient

from app.config import Settings
from app.models import Chat, ChatPaper, Paper
from app.services.library import delete_paper
from app.services.vectorstore import VectorStoreService


class FixedEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0] + [0.0] * 1023


def test_delete_paper_removes_file_links_row_and_vectors(db_session, tmp_path):
    paper_id = str(uuid4())
    source = tmp_path / "paper.pdf"
    converted = tmp_path / "paper.converted.pdf"
    source.write_bytes(b"sample pdf")
    converted.write_bytes(b"converted pdf")
    chat = Chat(title="Reading")
    paper = Paper(
        id=paper_id,
        filename="paper.pdf",
        original_path=str(source),
        converted_pdf_path=str(converted),
        file_type="pdf",
        sha256="b" * 64,
    )
    db_session.add_all([chat, paper])
    db_session.flush()
    db_session.add(ChatPaper(chat_id=chat.id, paper_id=paper.id))
    db_session.commit()
    settings = Settings(
        _env_file=None,
        qdrant_path=tmp_path / "vectors",
        qdrant_collection="delete_test",
    )
    client = QdrantClient(":memory:")
    embedding = FixedEmbeddings()
    vectors = VectorStoreService(settings, embedding, client, "local")
    vectors.ensure_collection()
    vectors.add_chunks(
        [
            Document(
                page_content="A paper chunk",
                metadata={
                    "paper_id": paper_id,
                    "paper_title": "paper",
                    "filename": "paper.pdf",
                    "chunk_index": 0,
                    "section_path": "Methods",
                    "page_numbers": [1],
                    "chunk_type": "text",
                },
            )
        ]
    )
    chunks = vectors.list_paper_chunks(paper_id, offset=0, limit=1)
    assert len(chunks) == 1
    assert chunks[0]["chunk_index"] == 0
    assert chunks[0]["text"] == "A paper chunk"
    assert vectors.inspect_paper(paper_id)["vector_dimensions"] == 1024

    assert delete_paper(db_session, paper_id, vectors)

    assert client.count(collection_name=settings.qdrant_collection, exact=True).count == 0
    assert not source.exists()
    assert not converted.exists()
    assert db_session.get(Paper, paper_id) is None
    assert db_session.get(ChatPaper, (chat.id, paper_id)) is None
    client.close()
