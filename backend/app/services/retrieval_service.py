import logging
import time
from dataclasses import dataclass
from uuid import UUID, uuid5

from langchain_core.documents import Document
from sqlalchemy.orm import Session

from app.models import Chat
from app.repositories.papers import ready_chat_paper_ids
from app.services.positioning import HighlightBox
from app.services.vectorstore import VectorStoreService

logger = logging.getLogger(__name__)


class NoReadyPapersError(ValueError):
    pass


@dataclass(frozen=True)
class RetrievedChunk:
    rank: int
    score: float
    chunk_id: str
    text: str
    paper_id: str
    paper_title: str
    filename: str
    section_path: str
    page_numbers: list[int]
    chunk_type: str
    highlights: list[HighlightBox]


@dataclass(frozen=True)
class RetrievalResponse:
    query: str
    results: list[RetrievedChunk]
    took_ms: int


class RetrievalService:
    def __init__(self, session: Session, vectorstore: VectorStoreService) -> None:
        self.session = session
        self.vectorstore = vectorstore

    def search(
        self,
        chat_id: str,
        query: str,
        top_k: int,
        paper_ids: list[str] | None = None,
    ) -> RetrievalResponse:
        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("Query must not be empty")
        if len(normalized_query) > 2000:
            raise ValueError("Query must be 2000 characters or fewer")
        if not 1 <= top_k <= 20:
            raise ValueError("top_k must be between 1 and 20")
        if self.session.get(Chat, chat_id) is None:
            raise LookupError(f"Chat {chat_id} was not found")

        ready_ids = ready_chat_paper_ids(self.session, chat_id)
        if not ready_ids:
            raise NoReadyPapersError("This chat has no ready papers to search")
        ready_set = set(ready_ids)
        selected_ids = (
            list(dict.fromkeys(paper_id for paper_id in paper_ids if paper_id in ready_set))
            if paper_ids is not None
            else ready_ids
        )
        if not selected_ids:
            raise NoReadyPapersError("None of the selected papers are ready in this chat")

        started = time.perf_counter()
        matches = self.vectorstore.search(normalized_query, selected_ids, top_k)
        results = [
            _to_retrieved_chunk(document, score, rank)
            for rank, (document, score) in enumerate(matches, start=1)
        ]
        took_ms = round((time.perf_counter() - started) * 1000)
        logger.info(
            "Chat retrieval chat_id=%s papers=%d top_k=%d latency_ms=%d query=%r",
            chat_id,
            len(selected_ids),
            top_k,
            took_ms,
            normalized_query,
        )
        return RetrievalResponse(normalized_query, results, took_ms)


def _to_retrieved_chunk(document: Document, score: float, rank: int) -> RetrievedChunk:
    metadata = document.metadata
    paper_id = str(metadata["paper_id"])
    chunk_index = int(metadata.get("chunk_index", 0))
    return RetrievedChunk(
        rank=rank,
        score=float(score),
        chunk_id=str(
            metadata.get("chunk_id") or uuid5(UUID(paper_id), str(chunk_index))
        ),
        text=document.page_content,
        paper_id=paper_id,
        paper_title=str(metadata.get("paper_title") or metadata.get("filename") or ""),
        filename=str(metadata.get("filename") or ""),
        section_path=str(metadata.get("section_path") or ""),
        page_numbers=[int(page) for page in metadata.get("page_numbers", [])],
        chunk_type=str(metadata.get("chunk_type") or "text"),
        highlights=[
            highlight
            for highlight in metadata.get("highlights", [])
            if isinstance(highlight, dict)
        ],
    )
