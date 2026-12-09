import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import Settings
from app.services.positioning import (
    HighlightBox,
    PageSize,
    merge_adjacent_highlights,
    normalize_bbox,
)

logger = logging.getLogger(__name__)
_PAGE_MARKER = re.compile(
    r"^\s*<!--\s*(?:page(?:_number)?\s*[:=]\s*|page\s+)(\d+)\s*-->\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ChunkRecord:
    text: str
    section_path: str
    page_numbers: list[int]
    chunk_type: str
    highlights: list[HighlightBox] = field(default_factory=list)


def page_sizes_for_document(document: Any, pdf_path: Path | None = None) -> list[PageSize]:
    pages = getattr(document, "pages", None) or {}
    rotations: dict[int, int] = {}
    if pdf_path is not None:
        import pypdfium2 as pdfium

        pdf_document = pdfium.PdfDocument(str(pdf_path))
        try:
            rotations = {
                index + 1: int(pdf_document[index].get_rotation())
                for index in range(len(pdf_document))
            }
        finally:
            pdf_document.close()

    page_sizes: list[PageSize] = []
    for key, page in pages.items():
        page_number = int(getattr(page, "page_no", None) or key)
        size = getattr(page, "size", None)
        try:
            width = float(getattr(size, "width"))
            height = float(getattr(size, "height"))
        except (AttributeError, TypeError, ValueError):
            continue
        if width <= 0 or height <= 0:
            continue
        page_sizes.append(
            {
                "page": page_number,
                "width": width,
                "height": height,
                "rotation": rotations.get(
                    page_number, int(getattr(page, "rotation", 0) or 0)
                ),
            }
        )
    return page_sizes


def _docling_chunking(
    document: Any, settings: Settings, page_sizes: list[PageSize]
) -> list[ChunkRecord]:
    from docling.chunking import HybridChunker
    from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer

    tokenizer = HuggingFaceTokenizer.from_pretrained(
        settings.embedding_model_name, max_tokens=settings.chunk_size_tokens
    )
    chunker = HybridChunker(tokenizer=tokenizer, merge_peers=True, repeat_table_header=True)
    page_size_by_number = {page["page"]: page for page in page_sizes}
    chunks: list[ChunkRecord] = []
    for chunk in chunker.chunk(document):
        headings = getattr(chunk.meta, "headings", None) or []
        section_path = " > ".join(str(heading).strip() for heading in headings if heading)
        item_list = getattr(chunk.meta, "doc_items", None) or []
        page_numbers = sorted(
            {
                int(provenance.page_no)
                for item in item_list
                for provenance in (getattr(item, "prov", None) or [])
                if getattr(provenance, "page_no", None) is not None
            }
        )
        highlights = merge_adjacent_highlights(
            [
                highlight
                for item in item_list
                for provenance in (getattr(item, "prov", None) or [])
                if getattr(provenance, "page_no", None) is not None
                and (page_size := page_size_by_number.get(int(provenance.page_no)))
                is not None
                and (bbox := getattr(provenance, "bbox", None)) is not None
                and (highlight := normalize_bbox(bbox, page_size)) is not None
            ]
        )
        labels = {str(getattr(item, "label", "")).lower() for item in item_list}
        chunk_type = "table" if any("table" in label for label in labels) else "text"
        body = str(getattr(chunk, "text", "")).strip()
        if not body:
            continue
        text = f"{section_path}\n\n{body}" if section_path else body
        chunks.append(ChunkRecord(text, section_path, page_numbers, chunk_type, highlights))
    return chunks


def _export_markdown(document: Any) -> str:
    exporter = getattr(document, "export_to_markdown", None)
    if callable(exporter):
        return str(exporter())
    return str(document)


def _recursive_chunking(markdown: str, settings: Settings) -> list[ChunkRecord]:
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.recursive_chunk_size,
        chunk_overlap=settings.recursive_chunk_overlap,
    )
    chunks: list[ChunkRecord] = []
    heading_path: list[str] = []
    page_number: int | None = None
    content: list[str] = []

    def flush_section() -> None:
        body = "\n".join(content).strip()
        if not body:
            content.clear()
            return
        section_path = " > ".join(heading_path)
        prefix = f"{section_path}\n\n" if section_path else ""
        for text in splitter.split_text(body):
            if text.strip():
                embedded_text = f"{prefix}{text}" if prefix else text
                chunks.append(
                    ChunkRecord(
                        embedded_text,
                        section_path,
                        [page_number] if page_number is not None else [],
                        "table" if text.lstrip().startswith("|") else "text",
                        [],
                    )
                )
        content.clear()

    for line in markdown.splitlines():
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        page_marker = _PAGE_MARKER.match(line)
        if heading:
            flush_section()
            level = len(heading.group(1))
            heading_path[:] = heading_path[: level - 1]
            heading_path.append(heading.group(2).strip())
        elif page_marker:
            flush_section()
            page_number = int(page_marker.group(1))
        else:
            content.append(line)
    flush_section()
    return chunks


def chunk_document(
    document: Any,
    settings: Settings,
    page_sizes: list[PageSize] | None = None,
) -> list[ChunkRecord]:
    markdown = _export_markdown(document)
    page_sizes = page_sizes if page_sizes is not None else page_sizes_for_document(document)
    if settings.chunking_strategy == "recursive":
        return _recursive_chunking(markdown, settings)
    try:
        chunks = _docling_chunking(document, settings, page_sizes)
        if chunks:
            return chunks
        logger.warning("Hybrid chunking returned no chunks; falling back to recursive splitting")
    except Exception:
        logger.exception("Hybrid chunking failed; falling back to recursive splitting")
    return _recursive_chunking(markdown, settings)


def convert_document(file_path: Path, settings: Settings) -> Any:
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import AcceleratorOptions, PdfPipelineOptions
    from docling.document_converter import DocumentConverter
    from docling.document_converter import PdfFormatOption

    pdf_options = PdfPipelineOptions(
        accelerator_options=AcceleratorOptions(device=settings.docling_device)
    )
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_options)}
    )
    return converter.convert(file_path).document
