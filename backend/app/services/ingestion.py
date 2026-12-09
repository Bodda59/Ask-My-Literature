import logging
import threading
import time
from pathlib import Path

from langchain_core.documents import Document
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database import SessionLocal
from app.models import Paper
from app.services.chunking import (
    ChunkRecord,
    chunk_document,
    convert_document,
    page_sizes_for_document,
)
from app.services.embeddings import BgeM3Embeddings
from app.services.docx_conversion import convert_docx_to_pdf
from app.services.positioning import PageSize
from app.services.vectorstore import VectorStoreService

logger = logging.getLogger(__name__)
CHUNK_SCHEMA_VERSION = 2
_paper_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def paper_lock(paper_id: str) -> threading.Lock:
    with _locks_guard:
        return _paper_locks.setdefault(paper_id, threading.Lock())


class IngestionService:
    def __init__(
        self,
        settings: Settings,
        embeddings: BgeM3Embeddings,
        vectors: VectorStoreService,
        session_factory: sessionmaker[Session] = SessionLocal,
    ) -> None:
        self.settings = settings
        self.embeddings = embeddings
        self.vectors = vectors
        self.session_factory = session_factory

    def process_paper(self, paper_id: str, *, replace_existing: bool = False) -> None:
        with paper_lock(paper_id):
            with self.session_factory() as session:
                paper = session.get(Paper, paper_id)
                if paper is None:
                    logger.info("Skipping ingestion for deleted paper %s", paper_id)
                    return
                if paper.status == "ready" and not replace_existing:
                    return
                paper.status = "processing"
                paper.error_message = None
                session.commit()
                file_path = Path(paper.original_path)
                filename = paper.filename
                title = Path(filename).stem
                file_type = paper.file_type

            try:
                if replace_existing:
                    self.vectors.delete_paper_vectors(paper_id)
                parsed_path = (
                    convert_docx_to_pdf(file_path, self.settings)
                    if file_type == "docx"
                    else file_path
                )
                if file_type == "docx":
                    with self.session_factory() as session:
                        paper = session.get(Paper, paper_id)
                        if paper is None:
                            return
                        paper.converted_pdf_path = str(parsed_path)
                        session.commit()

                started = time.perf_counter()
                document = convert_document(parsed_path, self.settings)
                extracted_title = getattr(document, "title", None)
                metadata = getattr(document, "metadata", None)
                if isinstance(metadata, dict):
                    extracted_title = extracted_title or metadata.get("title")
                if extracted_title and str(extracted_title).strip():
                    title = str(extracted_title).strip()
                page_sizes: list[PageSize] = page_sizes_for_document(document, parsed_path)
                num_pages = len(page_sizes) or None
                logger.info("Parsed %s in %.2fs", filename, time.perf_counter() - started)

                started = time.perf_counter()
                chunks: list[ChunkRecord] = chunk_document(
                    document, self.settings, page_sizes
                )
                logger.info(
                    "Chunked %s into %d chunks in %.2fs",
                    filename,
                    len(chunks),
                    time.perf_counter() - started,
                )
                if not chunks:
                    raise ValueError("No readable text was extracted from this document")

                with self.session_factory() as session:
                    paper = session.get(Paper, paper_id)
                    if paper is None:
                        return
                    paper.title = title
                    paper.num_pages = num_pages
                    paper.page_sizes = page_sizes
                    session.commit()

                documents = [
                    Document(
                        page_content=chunk.text,
                        metadata={
                            "paper_id": paper_id,
                            "paper_title": title,
                            "filename": filename,
                            "chunk_index": chunk_index,
                            "section_path": chunk.section_path,
                            "page_numbers": chunk.page_numbers,
                            "chunk_type": chunk.chunk_type,
                            "highlights": chunk.highlights,
                            "schema_version": CHUNK_SCHEMA_VERSION,
                        },
                    )
                    for chunk_index, chunk in enumerate(chunks)
                ]
                started = time.perf_counter()
                self.vectors.add_chunks(documents)
                logger.info(
                    "Embedded and stored %d chunks in %.2fs",
                    len(chunks),
                    time.perf_counter() - started,
                )

                with self.session_factory() as session:
                    paper = session.get(Paper, paper_id)
                    if paper is None:
                        self.vectors.delete_paper_vectors(paper_id)
                        return
                    paper.num_chunks = len(chunks)
                    paper.status = "ready"
                    paper.error_message = None
                    session.commit()
                logger.info("Finished ingestion for %s", filename)
            except Exception as error:
                logger.exception("Ingestion failed for %s", filename)
                try:
                    self.vectors.delete_paper_vectors(paper_id)
                except Exception:
                    logger.exception("Failed to remove partial vectors for paper %s", paper_id)
                with self.session_factory() as session:
                    paper = session.get(Paper, paper_id)
                    if paper is not None:
                        paper.status = "failed"
                        paper.error_message = str(error)[:2000]
                        session.commit()

