from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    app_name: str = "Research Paper Chat"
    database_url: str = "sqlite:///./data/research_chat.db"
    upload_dir: Path = Path("data/uploads")
    qdrant_url: str | None = None
    qdrant_path: Path = Path("data/qdrant")
    qdrant_collection: str = "research_paper_chunks"
    embedding_model_name: str = Field(
        default="BAAI/bge-m3",
        validation_alias=AliasChoices("EMBEDDING_MODEL", "EMBEDDING_MODEL_NAME"),
    )
    embedding_device: str = "cpu"
    docling_device: str = "cpu"
    embedding_batch_size: int = 16
    retrieval_top_k: int = Field(
        default=6,
        ge=1,
        le=20,
        validation_alias=AliasChoices("RETRIEVAL_TOP_K", "retrieval_top_k"),
    )
    load_embeddings_on_startup: bool = True
    max_upload_mb: int = 50
    chunking_strategy: Literal["hybrid", "recursive"] = "hybrid"
    chunk_size_tokens: int = 512
    recursive_chunk_size: int = 1000
    recursive_chunk_overlap: int = 150
    libreoffice_binary: str = "soffice"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def ensure_directories(self) -> None:
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.qdrant_path.mkdir(parents=True, exist_ok=True)
        Path(self.database_url.removeprefix("sqlite:///")).parent.mkdir(
            parents=True, exist_ok=True
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
