import logging

from sqlalchemy import select

from app.config import get_settings
from app.database import SessionLocal, create_database
from app.models import Paper
from app.services.embeddings import BgeM3Embeddings
from app.services.ingestion import IngestionService
from app.services.vectorstore import create_vector_store

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger(__name__)


def main() -> None:
    settings = get_settings()
    settings.ensure_directories()
    create_database()
    embeddings = BgeM3Embeddings(settings)
    embeddings.load()
    vectors = create_vector_store(settings, embeddings)
    if not vectors.available:
        raise RuntimeError(
            f"Cannot reindex papers because Qdrant is unavailable: "
            f"{vectors.unavailable_reason or 'connection failed'}"
        )

    try:
        with SessionLocal() as session:
            paper_ids = list(session.scalars(select(Paper.id).order_by(Paper.created_at)))
        ingestion = IngestionService(settings, embeddings, vectors)
        for paper_id in paper_ids:
            logger.info("Reindexing paper %s", paper_id)
            ingestion.process_paper(paper_id, replace_existing=True)

        with SessionLocal() as session:
            failures = list(
                session.scalars(
                    select(Paper).where(Paper.status == "failed").order_by(Paper.created_at)
                )
            )
        if failures:
            messages = [f"{paper.id} ({paper.filename}): {paper.error_message}" for paper in failures]
            raise RuntimeError("Some papers failed to reindex:\n" + "\n".join(messages))
        logger.info("Reindexed %d papers", len(paper_ids))
    finally:
        if vectors.client is not None:
            vectors.client.close()


if __name__ == "__main__":
    main()
