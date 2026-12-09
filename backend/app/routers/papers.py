from collections.abc import Iterator
from email.utils import formatdate
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Paper
from app.repositories.papers import chat_counts, get_paper, list_papers
from app.schemas import (
    PageSizeRead,
    PaperChunksResponse,
    PaperChunkRead,
    PaperList,
    PaperPagesRead,
    PaperRead,
)
from app.services.ingestion import paper_lock
from app.services.library import delete_paper
from app.services.uploads import store_upload, validate_upload
from app.services.vectorstore import VectorStoreService, VectorStoreUnavailableError

router = APIRouter(prefix="/api/papers", tags=["papers"])
FILE_BLOCK_SIZE = 1024 * 1024


def _paper_read(paper: Paper, chat_count: int = 0) -> PaperRead:
    return PaperRead.model_validate(paper).model_copy(update={"chat_count": chat_count})


@router.post("", response_model=PaperList, status_code=202)
async def upload_papers(
    request: Request,
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    session: Session = Depends(get_db),
) -> PaperList:
    vectors: VectorStoreService = request.app.state.vectors
    if not vectors.available:
        raise HTTPException(
            status_code=503,
            detail="Vector database is unavailable. Check Qdrant and try again.",
        )
    settings = get_settings()
    for upload in files:
        validate_upload(upload, settings)
    papers: list[PaperRead] = []
    counts = chat_counts(session)
    for upload in files:
        paper, is_new = await store_upload(upload, session, settings)
        if is_new:
            background_tasks.add_task(request.app.state.ingestion.process_paper, paper.id)
        papers.append(_paper_read(paper, counts.get(paper.id, 0)))
    return PaperList(papers=papers)


@router.get("", response_model=PaperList)
def get_papers(session: Session = Depends(get_db)) -> PaperList:
    counts = chat_counts(session)
    return PaperList(
        papers=[_paper_read(paper, counts.get(paper.id, 0)) for paper in list_papers(session)]
    )


@router.get("/{paper_id}", response_model=PaperRead)
def get_paper_details(paper_id: str, session: Session = Depends(get_db)) -> PaperRead:
    paper = get_paper(session, paper_id)
    if paper is None:
        raise HTTPException(status_code=404, detail="Paper not found")
    return _paper_read(paper, chat_counts(session).get(paper.id, 0))


@router.get("/{paper_id}/pages", response_model=PaperPagesRead)
def get_paper_pages(paper_id: str, session: Session = Depends(get_db)) -> PaperPagesRead:
    paper = get_paper(session, paper_id)
    if paper is None:
        raise HTTPException(status_code=404, detail="Paper not found")
    return PaperPagesRead(
        paper_id=paper.id,
        page_count=paper.num_pages or len(paper.page_sizes or []),
        pages=[PageSizeRead.model_validate(page) for page in paper.page_sizes or []],
    )


@router.get("/{paper_id}/file")
def get_paper_file(
    paper_id: str,
    request: Request,
    session: Session = Depends(get_db),
) -> StreamingResponse:
    paper = get_paper(session, paper_id)
    if paper is None:
        raise HTTPException(status_code=404, detail="Paper not found")

    settings = get_settings()
    upload_root = Path(settings.upload_dir).resolve()
    source_path = Path(paper.converted_pdf_path or paper.original_path)
    try:
        file_path = source_path.resolve(strict=True)
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail="Paper PDF file not found") from error
    if not file_path.is_relative_to(upload_root):
        raise HTTPException(status_code=404, detail="Paper PDF file not found")
    if file_path.suffix.lower() != ".pdf":
        raise HTTPException(
            status_code=409,
            detail="This DOCX has not been converted to PDF yet. Reindex it after installing LibreOffice.",
        )

    file_size = file_path.stat().st_size
    modified = formatdate(file_path.stat().st_mtime, usegmt=True)
    etag = f'"{file_path.stat().st_mtime_ns:x}-{file_size:x}"'
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=3600",
        "ETag": etag,
        "Last-Modified": modified,
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(Path(paper.filename).stem + '.pdf')}",
    }

    range_header = request.headers.get("range")
    if_range = request.headers.get("if-range")
    if if_range and if_range not in (etag, modified):
        range_header = None

    status_code = 200
    start, end = 0, file_size - 1
    if range_header is not None:
        try:
            start, end = _parse_byte_range(range_header, file_size)
        except ValueError as error:
            raise HTTPException(
                status_code=416,
                detail="Requested byte range is not satisfiable",
                headers={"Content-Range": f"bytes */{file_size}"},
            ) from error
        status_code = 206
        headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"

    length = max(0, end - start + 1)
    headers["Content-Length"] = str(length)
    return StreamingResponse(
        _read_file_range(file_path, start, length),
        status_code=status_code,
        media_type="application/pdf",
        headers=headers,
    )


@router.get("/{paper_id}/chunks", response_model=PaperChunksResponse)
def get_paper_chunks(
    paper_id: str,
    request: Request,
    offset: int = 0,
    limit: int = 50,
    session: Session = Depends(get_db),
) -> PaperChunksResponse:
    paper = get_paper(session, paper_id)
    if paper is None:
        raise HTTPException(status_code=404, detail="Paper not found")
    if offset < 0:
        raise HTTPException(status_code=422, detail="offset must be non-negative")
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
    vectors: VectorStoreService = request.app.state.vectors
    try:
        chunks = vectors.list_paper_chunks(paper_id, offset, limit)
    except VectorStoreUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    return PaperChunksResponse(
        paper_id=paper_id,
        offset=offset,
        limit=limit,
        total=paper.num_chunks,
        chunks=[PaperChunkRead.model_validate(chunk) for chunk in chunks],
    )


@router.post("/{paper_id}/reindex", response_model=PaperRead, status_code=202)
def reindex_paper(
    paper_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_db),
) -> PaperRead:
    vectors: VectorStoreService = request.app.state.vectors
    if not vectors.available:
        raise HTTPException(
            status_code=503,
            detail="Vector database is unavailable. Check Qdrant and try again.",
        )
    with paper_lock(paper_id):
        paper = get_paper(session, paper_id)
        if paper is None:
            raise HTTPException(status_code=404, detail="Paper not found")
        if paper.status == "processing":
            raise HTTPException(status_code=409, detail="Paper is already processing")
        paper.status = "processing"
        paper.num_chunks = 0
        paper.page_sizes = None
        paper.error_message = None
        session.commit()
        session.refresh(paper)
    background_tasks.add_task(
        request.app.state.ingestion.process_paper,
        paper.id,
        replace_existing=True,
    )
    return _paper_read(paper, chat_counts(session).get(paper.id, 0))


@router.delete("/{paper_id}", status_code=204)
def delete_library_paper(
    paper_id: str,
    request: Request,
    session: Session = Depends(get_db),
) -> None:
    vectors: VectorStoreService = request.app.state.vectors
    try:
        deleted = delete_paper(session, paper_id, vectors)
    except VectorStoreUnavailableError as error:
        raise HTTPException(
            status_code=503,
            detail="Vector database is unavailable. Check Qdrant and try again.",
        ) from error
    if not deleted:
        raise HTTPException(status_code=404, detail="Paper not found")


def _parse_byte_range(value: str, file_size: int) -> tuple[int, int]:
    if not value.startswith("bytes=") or "," in value or file_size <= 0:
        raise ValueError("Invalid byte range")
    start_text, end_text = value[6:].split("-", maxsplit=1)
    if not start_text:
        suffix_length = int(end_text)
        if suffix_length <= 0:
            raise ValueError("Invalid suffix range")
        start = max(0, file_size - suffix_length)
        end = file_size - 1
    else:
        start = int(start_text)
        end = min(int(end_text), file_size - 1) if end_text else file_size - 1
    if start < 0 or start >= file_size or end < start:
        raise ValueError("Invalid byte range")
    return start, end


def _read_file_range(path: Path, start: int, length: int) -> Iterator[bytes]:
    remaining = length
    with path.open("rb") as file:
        file.seek(start)
        while remaining:
            block = file.read(min(FILE_BLOCK_SIZE, remaining))
            if not block:
                break
            remaining -= len(block)
            yield block
