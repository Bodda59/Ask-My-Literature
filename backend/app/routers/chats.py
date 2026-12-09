from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Chat, ChatPaper, Paper, utc_now
from app.repositories.chats import assign_papers, get_chat, get_papers, list_chats
from app.schemas import (
    ChatCreate,
    ChatPaperRead,
    ChatRead,
    ChatRename,
    ChatSearchRequest,
    ChatSearchResponse,
    PaperAssignment,
    PaperList,
    SearchPaperRead,
    SearchResultRead,
)
from app.schemas import PaperRead
from app.services.retrieval_service import NoReadyPapersError, RetrievalService
from app.services.uploads import store_upload, validate_upload
from app.services.vectorstore import VectorStoreUnavailableError

router = APIRouter(prefix="/api/chats", tags=["chats"])


def _chat_read(chat: Chat, paper_count: int) -> ChatRead:
    return ChatRead(
        id=chat.id,
        title=chat.title,
        created_at=chat.created_at,
        updated_at=chat.updated_at,
        paper_count=paper_count,
    )


def _require_chat(session: Session, chat_id: str) -> Chat:
    chat = get_chat(session, chat_id)
    if chat is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    return chat


@router.post("/{chat_id}/search", response_model=ChatSearchResponse)
def search_chat(
    chat_id: str,
    body: ChatSearchRequest,
    request: Request,
    session: Session = Depends(get_db),
) -> ChatSearchResponse:
    settings = get_settings()
    service = RetrievalService(session, request.app.state.vectors)
    try:
        result = service.search(
            chat_id=chat_id,
            query=body.query,
            top_k=body.top_k or settings.retrieval_top_k,
            paper_ids=body.paper_ids,
        )
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except NoReadyPapersError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except VectorStoreUnavailableError as error:
        raise HTTPException(
            status_code=503,
            detail="Vector database is unavailable. Check Qdrant and try again.",
        ) from error
    results = [
        SearchResultRead(
            rank=chunk.rank,
            score=chunk.score,
            chunk_id=chunk.chunk_id,
            text=chunk.text,
            paper_id=chunk.paper_id,
            paper_title=chunk.paper_title,
            filename=chunk.filename,
            section_path=chunk.section_path,
            page_numbers=chunk.page_numbers,
            chunk_type=chunk.chunk_type,  # type: ignore[arg-type]
            highlights=chunk.highlights,
            file_url=f"/api/papers/{chunk.paper_id}/file",
        )
        for chunk in result.results
    ]
    grouped: dict[str, list[SearchResultRead]] = {}
    for chunk in results:
        grouped.setdefault(chunk.paper_id, []).append(chunk)
    papers = [
        SearchPaperRead(
            paper_id=paper_id,
            title=chunks[0].paper_title,
            best_score=max(chunk.score for chunk in chunks),
            result_count=len(chunks),
            chunk_ids=[chunk.chunk_id for chunk in chunks],
        )
        for paper_id, chunks in grouped.items()
    ]
    papers.sort(key=lambda paper: paper.best_score, reverse=True)

    return ChatSearchResponse(
        query=result.query,
        took_ms=result.took_ms,
        results=results,
        papers=papers,
    )


@router.post("", response_model=ChatRead, status_code=201)
def create_chat(body: ChatCreate, session: Session = Depends(get_db)) -> ChatRead:
    chat = Chat(title=body.title.strip() or "New research chat")
    session.add(chat)
    session.commit()
    session.refresh(chat)
    return _chat_read(chat, 0)


@router.get("", response_model=list[ChatRead])
def get_chats(session: Session = Depends(get_db)) -> list[ChatRead]:
    return [_chat_read(chat, count) for chat, count in list_chats(session)]


@router.patch("/{chat_id}", response_model=ChatRead)
def rename_chat(
    chat_id: str, body: ChatRename, session: Session = Depends(get_db)
) -> ChatRead:
    chat = _require_chat(session, chat_id)
    title = body.title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="Chat title cannot be blank")
    chat.title = title
    chat.updated_at = utc_now()
    session.commit()
    session.refresh(chat)
    return _chat_read(chat, len(chat.paper_links))


@router.delete("/{chat_id}", status_code=204)
def delete_chat(chat_id: str, session: Session = Depends(get_db)) -> None:
    chat = _require_chat(session, chat_id)
    session.delete(chat)
    session.commit()


@router.get("/{chat_id}/papers", response_model=list[ChatPaperRead])
def get_chat_papers(chat_id: str, session: Session = Depends(get_db)) -> list[ChatPaperRead]:
    _require_chat(session, chat_id)
    return [
        ChatPaperRead(
            **PaperRead.model_validate(paper).model_dump(),
            added_at=link.added_at,
        )
        for paper, link in get_papers(session, chat_id)
    ]


@router.post("/{chat_id}/papers", response_model=list[ChatPaperRead])
def add_chat_papers(
    chat_id: str, body: PaperAssignment, session: Session = Depends(get_db)
) -> list[ChatPaperRead]:
    chat = _require_chat(session, chat_id)
    paper_ids = list(dict.fromkeys(body.paper_ids))
    if paper_ids:
        existing = set(session.scalars(select(Paper.id).where(Paper.id.in_(paper_ids))))
        missing = [paper_id for paper_id in paper_ids if paper_id not in existing]
        if missing:
            raise HTTPException(status_code=404, detail=f"Papers not found: {', '.join(missing)}")
        assign_papers(session, chat, paper_ids)
    chat.updated_at = utc_now()
    session.commit()
    return get_chat_papers(chat_id, session)


@router.delete("/{chat_id}/papers/{paper_id}", status_code=204)
def remove_chat_paper(
    chat_id: str, paper_id: str, session: Session = Depends(get_db)
) -> None:
    _require_chat(session, chat_id)
    link = session.get(ChatPaper, (chat_id, paper_id))
    if link is None:
        raise HTTPException(status_code=404, detail="Paper is not assigned to this chat")
    session.delete(link)
    chat = _require_chat(session, chat_id)
    chat.updated_at = utc_now()
    session.commit()


@router.post("/{chat_id}/upload", response_model=PaperList, status_code=202)
async def upload_to_chat(
    chat_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    session: Session = Depends(get_db),
) -> PaperList:
    chat = _require_chat(session, chat_id)
    if not request.app.state.vectors.available:
        raise HTTPException(
            status_code=503,
            detail="Vector database is unavailable. Check Qdrant and try again.",
        )
    settings = get_settings()
    for upload in files:
        validate_upload(upload, settings)
    papers: list[PaperRead] = []
    for upload in files:
        paper, is_new = await store_upload(upload, session, settings)
        if is_new:
            background_tasks.add_task(request.app.state.ingestion.process_paper, paper.id)
        assign_papers(session, chat, [paper.id])
        papers.append(PaperRead.model_validate(paper))
    chat.updated_at = utc_now()
    session.commit()
    return PaperList(papers=papers)
