from uuid import uuid4

from app.models import Chat, ChatPaper, Paper
from app.repositories.chats import assign_papers, get_papers, list_chats


def test_assign_is_idempotent_and_unassign_only_removes_link(db_session):
    chat = Chat(title="Methods review")
    paper = Paper(
        id=str(uuid4()),
        filename="methods.pdf",
        original_path="/unused/methods.pdf",
        file_type="pdf",
        sha256="a" * 64,
    )
    db_session.add_all([chat, paper])
    db_session.commit()

    assign_papers(db_session, chat, [paper.id, paper.id])
    db_session.commit()
    assign_papers(db_session, chat, [paper.id])
    db_session.commit()
    assert list_chats(db_session)[0][1] == 1

    db_session.delete(db_session.get(ChatPaper, (chat.id, paper.id)))
    db_session.commit()
    assert get_papers(db_session, chat.id) == []
    assert db_session.get(Paper, paper.id) is not None
