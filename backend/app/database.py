from collections.abc import Generator

from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=connect_args)

if settings.database_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def enable_sqlite_foreign_keys(connection, _record) -> None:  # type: ignore[no-untyped-def]
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def create_database() -> None:
    from app import models

    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "sqlite":
        paper_columns = {column["name"] for column in inspect(engine).get_columns("papers")}
        with engine.begin() as connection:
            if "converted_pdf_path" not in paper_columns:
                connection.exec_driver_sql(
                    "ALTER TABLE papers ADD COLUMN converted_pdf_path VARCHAR(1024)"
                )
            if "page_sizes" not in paper_columns:
                connection.exec_driver_sql("ALTER TABLE papers ADD COLUMN page_sizes JSON")


def get_db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
