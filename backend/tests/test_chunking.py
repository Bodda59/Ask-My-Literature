from types import SimpleNamespace
from pathlib import Path

from app.config import Settings
from app.services.chunking import ChunkRecord, chunk_document, convert_document
from app.services.positioning import PageSize


class MarkdownDocument:
    def export_to_markdown(self) -> str:
        return "A study of careful research.\n\n| Term | Meaning |\n| --- | --- |\n| source | evidence |"


class StructuredMarkdownDocument:
    def export_to_markdown(self) -> str:
        return "# Methods\n## Training\n<!-- page: 2 -->\nParticipants were recruited."


def test_hybrid_chunk_records_preserve_structure_metadata(monkeypatch, tmp_path):
    class FakeTokenizer:
        @classmethod
        def from_pretrained(cls, *_args, **_kwargs):
            return cls()

    class FakeHybridChunker:
        def __init__(self, **options):
            assert options["merge_peers"] is True
            assert options["repeat_table_header"] is True

        def chunk(self, _document):
            provenance = [
                SimpleNamespace(
                    page_no=3,
                    bbox=SimpleNamespace(
                        l=10, t=160, r=50, b=100, coord_origin="BOTTOMLEFT"
                    ),
                ),
                SimpleNamespace(
                    page_no=1,
                    bbox=SimpleNamespace(
                        l=10, t=160, r=50, b=100, coord_origin="BOTTOMLEFT"
                    ),
                ),
                SimpleNamespace(
                    page_no=3,
                    bbox=SimpleNamespace(
                        l=10, t=160, r=50, b=100, coord_origin="BOTTOMLEFT"
                    ),
                ),
            ]
            items = [SimpleNamespace(label="TABLE", prov=provenance)]
            metadata = SimpleNamespace(
                headings=["2 Methods", "2.1 Training"], doc_items=items
            )
            return [
                SimpleNamespace(meta=metadata, text="| Steps | Values |\n| --- | --- |")
            ]

    monkeypatch.setattr("docling.chunking.HybridChunker", FakeHybridChunker)
    monkeypatch.setattr(
        "docling_core.transforms.chunker.tokenizer.huggingface.HuggingFaceTokenizer",
        FakeTokenizer,
    )
    settings = Settings(_env_file=None, chunking_strategy="hybrid", qdrant_path=tmp_path / "vectors")

    page_sizes: list[PageSize] = [
        {"page": number, "width": 100.0, "height": 200.0, "rotation": 0}
        for number in (1, 3)
    ]
    chunks = chunk_document(MarkdownDocument(), settings, page_sizes)

    assert len(chunks) == 1
    assert chunks[0].text.startswith("2 Methods > 2.1 Training\n\n")
    assert chunks[0].section_path == "2 Methods > 2.1 Training"
    assert chunks[0].page_numbers == [1, 3]
    assert chunks[0].chunk_type == "table"
    assert [highlight["page"] for highlight in chunks[0].highlights] == [1, 3]


def test_recursive_fallback_returns_typed_records(tmp_path):
    settings = Settings(
        _env_file=None,
        chunking_strategy="recursive",
        recursive_chunk_size=48,
        recursive_chunk_overlap=4,
        qdrant_path=tmp_path / "vectors",
    )

    chunks = chunk_document(MarkdownDocument(), settings)

    assert chunks
    assert all(isinstance(chunk, ChunkRecord) and chunk.text.strip() for chunk in chunks)
    assert all(chunk.page_numbers == [] and chunk.section_path == "" for chunk in chunks)
    assert {chunk.chunk_type for chunk in chunks} <= {"text", "table"}


def test_recursive_fallback_keeps_markdown_heading_and_page_context(tmp_path):
    settings = Settings(
        _env_file=None,
        chunking_strategy="recursive",
        qdrant_path=tmp_path / "vectors",
    )

    chunks = chunk_document(StructuredMarkdownDocument(), settings)

    assert len(chunks) == 1
    assert chunks[0].section_path == "Methods > Training"
    assert chunks[0].page_numbers == [2]
    assert chunks[0].text.startswith("Methods > Training\n\n")


def test_pdf_converter_uses_configured_docling_device(monkeypatch, tmp_path):
    from docling.datamodel.base_models import InputFormat

    captured = {}
    parsed_document = object()

    class FakeConverter:
        def __init__(self, *, format_options):
            captured["format_options"] = format_options

        def convert(self, file_path):
            captured["file_path"] = file_path
            return SimpleNamespace(document=parsed_document)

    monkeypatch.setattr("docling.document_converter.DocumentConverter", FakeConverter)
    settings = Settings(
        _env_file=None,
        docling_device="cpu",
        qdrant_path=tmp_path / "vectors",
    )

    result = convert_document(Path("sample.pdf"), settings)

    pdf_options = captured["format_options"][InputFormat.PDF].pipeline_options
    assert pdf_options.accelerator_options.device == "cpu"
    assert captured["file_path"] == Path("sample.pdf")
    assert result is parsed_document
