from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PaperRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    original_path: str
    file_type: Literal["pdf", "docx"]
    title: str | None
    num_pages: int | None
    num_chunks: int
    status: Literal["uploaded", "processing", "ready", "failed"]
    error_message: str | None
    created_at: datetime
    chat_count: int = 0


class PaperList(BaseModel):
    papers: list[PaperRead]


class ChatCreate(BaseModel):
    title: str = Field(default="New research chat", min_length=1, max_length=200)


class ChatRename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ChatRead(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    paper_count: int = 0


class PaperAssignment(BaseModel):
    paper_ids: list[str]


class ChatPaperRead(PaperRead):
    added_at: datetime


class SourceBoxRead(BaseModel):
    l: float
    t: float
    r: float
    b: float
    coord_origin: Literal["BOTTOMLEFT", "TOPLEFT"]


class HighlightRead(SourceBoxRead):
    page: int
    x: float
    y: float
    w: float
    h: float
    source_boxes: list[SourceBoxRead]


class PageSizeRead(BaseModel):
    page: int
    width: float
    height: float
    rotation: int = 0


class PaperPagesRead(BaseModel):
    paper_id: str
    page_count: int
    pages: list[PageSizeRead]


class HealthRead(BaseModel):
    status: str
    embedding_model: str
    embeddings_loaded: bool
    vector_store: str
    collection: str


class ChatSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    paper_ids: list[str] | None = None

    @field_validator("query")
    @classmethod
    def query_must_contain_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Query must not be empty")
        return normalized


class SearchResultRead(BaseModel):
    rank: int
    score: float
    chunk_id: str
    text: str
    paper_id: str
    paper_title: str
    filename: str
    section_path: str
    page_numbers: list[int]
    chunk_type: Literal["text", "table"]
    highlights: list[HighlightRead]
    file_url: str


class SearchPaperRead(BaseModel):
    paper_id: str
    title: str
    best_score: float
    result_count: int
    chunk_ids: list[str]


class ChatSearchResponse(BaseModel):
    query: str
    results: list[SearchResultRead]
    papers: list[SearchPaperRead]
    took_ms: int


class PaperChunkRead(BaseModel):
    id: str
    chunk_id: str | None = None
    paper_id: str
    paper_title: str
    filename: str
    chunk_index: int
    section_path: str
    page_numbers: list[int]
    chunk_type: Literal["text", "table"]
    text: str
    highlights: list[HighlightRead] = Field(default_factory=list)
    schema_version: int | None = None


class PaperChunksResponse(BaseModel):
    paper_id: str
    offset: int
    limit: int
    total: int
    chunks: list[PaperChunkRead]
