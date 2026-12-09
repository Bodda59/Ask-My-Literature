from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Chat, ChatPaper, Paper


def get_chat(session: Session, chat_id: str) -> Chat | None:
    return session.get(Chat, chat_id)


def list_chats(session: Session) -> list[tuple[Chat, int]]:
    rows = session.execute(
        select(Chat, func.count(ChatPaper.paper_id))
        .outerjoin(ChatPaper, ChatPaper.chat_id == Chat.id)
        .group_by(Chat.id)
        .order_by(Chat.updated_at.desc())
    )
    return list(rows)


def assign_papers(session: Session, chat: Chat, paper_ids: list[str]) -> None:
    existing = set(
        session.scalars(
            select(ChatPaper.paper_id).where(
                ChatPaper.chat_id == chat.id, ChatPaper.paper_id.in_(paper_ids)
            )
        )
    ) if paper_ids else set()
    for paper_id in dict.fromkeys(paper_ids):
        if paper_id not in existing:
            session.add(ChatPaper(chat_id=chat.id, paper_id=paper_id))


def get_papers(session: Session, chat_id: str) -> list[tuple[Paper, ChatPaper]]:
    rows = session.execute(
        select(Paper, ChatPaper)
        .join(ChatPaper, ChatPaper.paper_id == Paper.id)
        .where(ChatPaper.chat_id == chat_id)
        .order_by(ChatPaper.added_at.desc())
    )
    return list(rows)
