import shutil
import subprocess
import tempfile
from pathlib import Path

from app.config import Settings


def convert_docx_to_pdf(docx_path: Path, settings: Settings) -> Path:
    executable = shutil.which(settings.libreoffice_binary)
    if executable is None:
        raise RuntimeError(
            "LibreOffice is required to process DOCX files. Install LibreOffice and "
            f"make '{settings.libreoffice_binary}' available on PATH."
        )

    converted_path = docx_path.with_name(f"{docx_path.stem}.converted.pdf")
    try:
        with tempfile.TemporaryDirectory(prefix=".docx-convert-", dir=docx_path.parent) as temp_dir:
            result = subprocess.run(
                [
                    executable,
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    temp_dir,
                    str(docx_path),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=300,
            )
            generated_path = Path(temp_dir) / f"{docx_path.stem}.pdf"
            if result.returncode != 0 or not generated_path.is_file():
                detail = (result.stderr or result.stdout).strip()
                raise RuntimeError(
                    "LibreOffice could not convert the DOCX to PDF"
                    + (f": {detail[:500]}" if detail else "")
                )
            generated_path.replace(converted_path)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("LibreOffice timed out while converting the DOCX to PDF") from error
    return converted_path
