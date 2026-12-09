import hashlib
import logging
import tempfile
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Paper
from app.repositories.papers import get_by_hash

logger = logging.getLogger(__name__)
SUPPORTED_TYPES = {".pdf": "pdf", ".docx": "docx"}


def validate_upload(upload: UploadFile, settings: Settings) -> None:
    filename = Path((upload.filename or "").replace("\\", "/")).name
    extension = Path(filename).suffix.lower()
    if not filename or extension not in SUPPORTED_TYPES:
        raise HTTPException(status_code=415, detail="Only PDF and DOCX files are supported")
    if upload.size is not None and upload.size > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.max_upload_mb} MB upload limit",
        )


async def store_upload(upload: UploadFile, session: Session, settings: Settings) -> tuple[Paper, bool]:
    validate_upload(upload, settings)
    filename = Path((upload.filename or "").replace("\\", "/")).name
    extension = Path(filename).suffix.lower()

    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=".upload-", dir=settings.upload_dir, delete=False
        ) as temp_file:
            temp_path = Path(temp_file.name)
            while content := await upload.read(1024 * 1024):
                size += len(content)
                if size > settings.max_upload_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds the {settings.max_upload_mb} MB upload limit",
                    )
                digest.update(content)
                temp_file.write(content)
        if size == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")

        sha256 = digest.hexdigest()
        existing = get_by_hash(session, sha256)
        if existing is not None:
            temp_path.unlink(missing_ok=True)
            return existing, False

        paper_id = str(uuid4())
        destination = settings.upload_dir / f"{paper_id}{extension}"
        temp_path.replace(destination)
        paper = Paper(
            id=paper_id,
            filename=filename,
            original_path=str(destination),
            file_type=SUPPORTED_TYPES[extension],
            sha256=sha256,
            status="uploaded",
        )
        session.add(paper)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            destination.unlink(missing_ok=True)
            existing = get_by_hash(session, sha256)
            if existing is None:
                raise
            return existing, False
        session.refresh(paper)
        logger.info("Saved uploaded paper %s (%d bytes)", paper.id, size)
        return paper, True
    except Exception:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
