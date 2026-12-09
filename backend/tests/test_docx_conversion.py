import pytest

from app.config import Settings
from app.services.docx_conversion import convert_docx_to_pdf


def test_missing_libreoffice_reports_install_requirement(monkeypatch, tmp_path):
    source = tmp_path / "paper.docx"
    source.write_bytes(b"docx")
    monkeypatch.setattr("app.services.docx_conversion.shutil.which", lambda _name: None)
    settings = Settings(_env_file=None, qdrant_path=tmp_path / "vectors")

    with pytest.raises(RuntimeError, match="LibreOffice is required"):
        convert_docx_to_pdf(source, settings)
