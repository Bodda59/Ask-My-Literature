import logging
import threading
from typing import Any

from langchain_core.embeddings import Embeddings

from app.config import Settings

logger = logging.getLogger(__name__)


class BgeM3Embeddings(Embeddings):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._model: Any | None = None
        self._load_lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        if self._model is not None:
            return
        with self._load_lock:
            if self._model is not None:
                return
            from sentence_transformers import SentenceTransformer

            device = self.settings.embedding_device
            if device == "auto":
                import torch

                device = "cuda" if torch.cuda.is_available() else "cpu"
            logger.info("Loading embedding model %s on %s", self.settings.embedding_model_name, device)
            self._model = SentenceTransformer(self.settings.embedding_model_name, device=device)
            if self._model.get_sentence_embedding_dimension() != 1024:
                raise ValueError(f"{self.settings.embedding_model_name} must produce 1024 dimensions")
            logger.info("Embedding model loaded")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.load()
        vectors = self._model.encode(  # type: ignore[union-attr]
            texts,
            batch_size=self.settings.embedding_batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return vectors.tolist()

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]
