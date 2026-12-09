from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ChatPaper, Paper


def get_paper(session: Session, paper_id: str) -> Paper | None:
    return session.get(Paper, paper_id)


def get_by_hash(session: Session, sha256: str) -> Paper | None:
    return session.scalar(select(Paper).where(Paper.sha256 == sha256))


def list_papers(session: Session) -> list[Paper]:
    return list(session.scalars(select(Paper).order_by(Paper.created_at.desc())))


def chat_counts(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(ChatPaper.paper_id, func.count(ChatPaper.chat_id)).group_by(ChatPaper.paper_id)
    )
    return {paper_id: count for paper_id, count in rows}


def chat_paper_ids(session: Session, chat_id: str) -> list[str]:
    return list(
        session.scalars(select(ChatPaper.paper_id).where(ChatPaper.chat_id == chat_id))
    )


def ready_chat_paper_ids(session: Session, chat_id: str) -> list[str]:
    return list(
        session.scalars(
            select(ChatPaper.paper_id)
            .join(Paper, Paper.id == ChatPaper.paper_id)
            .where(ChatPaper.chat_id == chat_id, Paper.status == "ready")
        )
    )


def get_chat_papers(session: Session, chat_id: str) -> list[tuple[Paper, ChatPaper]]:
    rows = session.execute(
        select(Paper, ChatPaper)
        .join(ChatPaper, ChatPaper.paper_id == Paper.id)
        .where(ChatPaper.chat_id == chat_id)
        .order_by(ChatPaper.added_at.desc())
    )
    return list(rows)
