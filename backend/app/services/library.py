from pathlib import Path

from sqlalchemy.orm import Session

from app.models import Paper
from app.repositories.papers import chat_counts
from app.services.ingestion import paper_lock
from app.services.vectorstore import VectorStoreService


def delete_paper(session: Session, paper_id: str, vectors: VectorStoreService) -> bool:
    with paper_lock(paper_id):
        paper = session.get(Paper, paper_id)
        if paper is None:
            return False
        vectors.delete_paper_vectors(paper_id)
        paths = {Path(paper.original_path)}
        if paper.converted_pdf_path:
            paths.add(Path(paper.converted_pdf_path))
        for file_path in paths:
            file_path.unlink(missing_ok=True)
        session.delete(paper)
        session.commit()
        return True


def paper_chat_counts(session: Session) -> dict[str, int]:
    return chat_counts(session)
