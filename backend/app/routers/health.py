from fastapi import APIRouter, Request

from app.schemas import HealthRead

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthRead)
def health(request: Request) -> HealthRead:
    embeddings = request.app.state.embeddings
    vectors = request.app.state.vectors
    return HealthRead(
        status="ok",
        embedding_model=embeddings.settings.embedding_model_name,
        embeddings_loaded=embeddings.loaded,
        vector_store=vectors.mode,
        collection=vectors.collection,
    )
