import asyncio
from io import BytesIO

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import select

from app.config import Settings
from app.models import Paper
from app.services.uploads import store_upload


def test_identical_upload_reuses_original_paper(db_session, tmp_path):
    settings = Settings(
        _env_file=None,
        upload_dir=tmp_path / "uploads",
        max_upload_mb=1,
        qdrant_path=tmp_path / "vectors",
    )
    first, created = asyncio.run(
        store_upload(
            UploadFile(filename="first.pdf", file=BytesIO(b"same bytes")),
            db_session,
            settings,
        )
    )
    duplicate, created_duplicate = asyncio.run(
        store_upload(
            UploadFile(filename="renamed.docx", file=BytesIO(b"same bytes")),
            db_session,
            settings,
        )
    )

    assert created and not created_duplicate
    assert duplicate.id == first.id
    assert duplicate.filename == "first.pdf"
    assert len(list(db_session.scalars(select(Paper)))) == 1


def test_upload_limit_is_enforced_without_saving_a_paper(db_session, tmp_path):
    settings = Settings(
        _env_file=None,
        upload_dir=tmp_path / "uploads",
        max_upload_mb=1,
        qdrant_path=tmp_path / "vectors",
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            store_upload(
                UploadFile(filename="large.pdf", file=BytesIO(b"x" * (1024 * 1024 + 1))),
                db_session,
                settings,
            )
        )

    assert error.value.status_code == 413
    assert list(db_session.scalars(select(Paper))) == []
    assert list(settings.upload_dir.iterdir()) == []
