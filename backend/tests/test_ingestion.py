from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from langchain_core.documents import Document
from qdrant_client import QdrantClient
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.models import Paper
from app.services.chunking import ChunkRecord
from app.services.ingestion import IngestionService
from app.services.positioning import PageSize, normalize_bbox
from app.services.vectorstore import VectorStoreService


class FixedEmbeddings:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] + [0.0] * 1023 for _ in texts]


def test_ingestion_updates_paper_and_persists_chunk_payload(
    db_session: Session, tmp_path: Path, monkeypatch
):
    settings = Settings(
        _env_file=None,
        embedding_batch_size=1,
        upload_dir=tmp_path / "uploads",
        qdrant_path=tmp_path / "vectors",
        qdrant_collection="ingestion_test",
    )
    source = tmp_path / "sample.pdf"
    source.write_bytes(b"sample")
    paper = Paper(
        id=str(uuid4()),
        filename="sample.pdf",
        original_path=str(source),
        file_type="pdf",
        sha256="e" * 64,
        status="uploaded",
    )
    db_session.add(paper)
    db_session.commit()
    monkeypatch.setattr(
        "app.services.ingestion.convert_document",
        lambda _path, _settings: SimpleNamespace(
            title="Extracted research title",
            pages={1: SimpleNamespace(page_no=1, size=SimpleNamespace(width=100, height=200))},
        ),
    )
    page_sizes: list[PageSize] = [
        {"page": 1, "width": 100.0, "height": 200.0, "rotation": 0}
    ]
    monkeypatch.setattr(
        "app.services.ingestion.page_sizes_for_document",
        lambda _document, _path: page_sizes,
    )
    highlight = normalize_bbox(
        SimpleNamespace(l=10, t=160, r=50, b=100, coord_origin="BOTTOMLEFT"),
        page_sizes[0],
    )
    assert highlight is not None
    monkeypatch.setattr(
        "app.services.ingestion.chunk_document",
        lambda _document, _settings, _page_sizes: [
            ChunkRecord(
                "Methods\n\nA structured result.",
                "Methods",
                [1],
                "text",
                [highlight],
            )
        ],
    )

    client = QdrantClient(":memory:")
    vectors = VectorStoreService(settings, FixedEmbeddings(), client, "local")  # type: ignore[arg-type]
    vectors.ensure_collection()
    vectors.add_chunks(
        [
            Document(
                page_content="Old chunk that must be replaced.",
                metadata={
                    "paper_id": paper.id,
                    "paper_title": "Old title",
                    "filename": "sample.pdf",
                    "chunk_index": 99,
                    "section_path": "",
                    "page_numbers": [1],
                    "chunk_type": "text",
                },
            )
        ]
    )
    factory = sessionmaker(
        bind=db_session.get_bind(), autoflush=False, expire_on_commit=False
    )
    ingestion = IngestionService(settings, FixedEmbeddings(), vectors, factory)  # type: ignore[arg-type]

    ingestion.process_paper(paper.id, replace_existing=True)

    db_session.expire_all()
    updated = db_session.get(Paper, paper.id)
    assert updated is not None
    assert updated.status == "ready"
    assert updated.title == "Extracted research title"
    assert updated.num_pages == 1
    assert updated.num_chunks == 1
    assert updated.page_sizes == page_sizes
    records, _ = client.scroll(
        collection_name=settings.qdrant_collection,
        with_payload=True,
        with_vectors=True,
    )
    assert len(records) == 1
    assert records[0].payload["paper_id"] == paper.id
    assert records[0].payload["section_path"] == "Methods"
    assert records[0].payload["schema_version"] == 2
    assert records[0].payload["highlights"][0]["x"] == 0.1
    assert records[0].payload["chunk_id"] == str(records[0].id)
    assert records[0].payload["chunk_index"] == 0
    assert len(records[0].vector) == 1024
    client.close()
