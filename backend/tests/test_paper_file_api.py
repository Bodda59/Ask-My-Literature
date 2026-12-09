from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import get_db
from app.models import Paper
from app.routers.papers import router as papers_router


def create_client(db_session) -> TestClient:
    application = FastAPI()
    application.include_router(papers_router)
    application.dependency_overrides[get_db] = lambda: db_session
    return TestClient(application)


def create_reindex_client(db_session, vectors, ingestion) -> TestClient:
    application = FastAPI()
    application.state.vectors = vectors
    application.state.ingestion = ingestion
    application.include_router(papers_router)
    application.dependency_overrides[get_db] = lambda: db_session
    return TestClient(application)


def create_paper(db_session, path, *, file_type="pdf", converted_path=None) -> Paper:
    paper = Paper(
        id=str(uuid4()),
        filename=path.name,
        original_path=str(path),
        converted_pdf_path=str(converted_path) if converted_path else None,
        file_type=file_type,
        sha256=uuid4().hex.ljust(64, "0"),
        status="ready",
        num_pages=1,
        page_sizes=[{"page": 1, "width": 612.0, "height": 792.0, "rotation": 0}],
    )
    db_session.add(paper)
    db_session.commit()
    return paper


def test_pdf_file_endpoint_serves_requested_range_and_page_metadata(
    db_session, tmp_path, monkeypatch
):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    source = upload_dir / "paper.pdf"
    source.write_bytes(b"0123456789")
    paper = create_paper(db_session, source)
    monkeypatch.setattr(
        "app.routers.papers.get_settings",
        lambda: Settings(_env_file=None, upload_dir=upload_dir, qdrant_path=tmp_path / "vectors"),
    )
    client = create_client(db_session)

    response = client.get(f"/api/papers/{paper.id}/file", headers={"Range": "bytes=2-5"})
    pages = client.get(f"/api/papers/{paper.id}/pages")

    assert response.status_code == 206
    assert response.content == b"2345"
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-range"] == "bytes 2-5/10"
    assert response.headers["cache-control"].startswith("private")
    assert pages.json() == {
        "paper_id": paper.id,
        "page_count": 1,
        "pages": [{"page": 1, "width": 612.0, "height": 792.0, "rotation": 0}],
    }


def test_docx_file_endpoint_serves_converted_pdf_and_missing_paper_is_404(
    db_session, tmp_path, monkeypatch
):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    source = upload_dir / "paper.docx"
    converted = upload_dir / "paper.converted.pdf"
    source.write_bytes(b"docx source")
    converted.write_bytes(b"%PDF-1.7 converted")
    paper = create_paper(
        db_session, source, file_type="docx", converted_path=converted
    )
    monkeypatch.setattr(
        "app.routers.papers.get_settings",
        lambda: Settings(_env_file=None, upload_dir=upload_dir, qdrant_path=tmp_path / "vectors"),
    )
    client = create_client(db_session)

    response = client.get(f"/api/papers/{paper.id}/file")
    missing = client.get(f"/api/papers/{uuid4()}/file")

    assert response.status_code == 200
    assert response.content == b"%PDF-1.7 converted"
    assert response.headers["content-type"] == "application/pdf"
    assert missing.status_code == 404


def test_pdf_file_endpoint_rejects_path_outside_upload_directory(
    db_session, tmp_path, monkeypatch
):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF")
    paper = create_paper(db_session, outside)
    monkeypatch.setattr(
        "app.routers.papers.get_settings",
        lambda: Settings(_env_file=None, upload_dir=upload_dir, qdrant_path=tmp_path / "vectors"),
    )

    response = create_client(db_session).get(f"/api/papers/{paper.id}/file")

    assert response.status_code == 404


def test_reindex_endpoint_schedules_replacement_and_marks_paper_processing(
    db_session, tmp_path
):
    source = tmp_path / "paper.pdf"
    source.write_bytes(b"%PDF")
    paper = create_paper(db_session, source)

    class Vectors:
        available = True

    class Ingestion:
        def __init__(self):
            self.calls = []

        def process_paper(self, paper_id, *, replace_existing=False):
            self.calls.append((paper_id, replace_existing))

    ingestion = Ingestion()
    response = create_reindex_client(db_session, Vectors(), ingestion).post(
        f"/api/papers/{paper.id}/reindex"
    )

    assert response.status_code == 202
    assert response.json()["status"] == "processing"
    assert response.json()["num_chunks"] == 0
    assert ingestion.calls == [(paper.id, True)]
