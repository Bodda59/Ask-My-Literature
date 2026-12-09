import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.database import create_database
from app.routers import chats, health, papers
from app.services.embeddings import BgeM3Embeddings
from app.services.ingestion import IngestionService
from app.services.vectorstore import create_vector_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings.ensure_directories()
    create_database()
    embeddings = BgeM3Embeddings(settings)
    vectors = create_vector_store(settings, embeddings)
    app.state.embeddings = embeddings
    app.state.vectors = vectors
    app.state.ingestion = IngestionService(settings, embeddings, vectors)
    if settings.load_embeddings_on_startup:
        embeddings.load()
    if vectors.available:
        logger.info(
            "Application ready on port 8001; connected to Qdrant mode=%s collection=%s",
            vectors.mode,
            vectors.collection,
        )
    else:
        logger.error(
            "Application ready on port 8001 without Qdrant; mode=%s collection=%s. "
            "Vector operations will return HTTP 503.",
            vectors.mode,
            vectors.collection,
        )
    yield
    if vectors.client is not None:
        vectors.client.close()


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Accept-Ranges",
        "Content-Range",
        "Content-Length",
        "ETag",
        "Last-Modified",
    ],
)
app.include_router(health.router)
app.include_router(papers.router)
app.include_router(chats.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8001)
