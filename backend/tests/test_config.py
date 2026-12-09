from pathlib import Path

from app.config import Settings


def test_qdrant_defaults_target_existing_local_store(monkeypatch) -> None:
    for name in ("QDRANT_URL", "QDRANT_PATH", "QDRANT_COLLECTION"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)

    assert settings.qdrant_url is None
    assert settings.qdrant_path == Path("data/qdrant")
    assert settings.qdrant_collection == "research_paper_chunks"


def test_blank_qdrant_url_selects_local_mode(monkeypatch) -> None:
    monkeypatch.setenv("QDRANT_URL", "")

    settings = Settings(_env_file=None)

    assert settings.qdrant_url is None
