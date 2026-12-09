# Folio — Research Paper Chat Workspace

A local-first workspace for a shared PDF/DOCX library and focused, multi-paper chats. Papers are parsed once, structurally chunked, embedded with local BGE-M3, and stored in Qdrant. Chat answering is intentionally not implemented yet.

## Project layout

```text
pyproject.toml         uv workspace root
uv.lock                shared locked backend dependency graph
backend/
  app/                 FastAPI routers, schemas, repositories, and services
  scripts/             Qdrant inspection and paper reindex utilities
  tests/               Focused ingestion, chat, deletion, and retrieval tests
  pyproject.toml       uv-managed Python 3.11+ dependencies
frontend/              React, TypeScript, Vite, and Tailwind UI
docker-compose.yml     Local Qdrant service
.env.example           Backend configuration template
```

## Run locally

Prerequisites: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node.js 20.19+ and npm. Docker is optional when using Qdrant's persistent local mode.

1. Copy `.env.example` to `backend/.env` (for example, `cp .env.example backend/.env`). The defaults use persistent local Qdrant at `backend/data/qdrant`, collection `research_paper_chunks`, matching the existing local vector data. A blank `QDRANT_URL` selects this mode.
2. To use Qdrant Server instead, start Docker Qdrant and set `QDRANT_URL=http://localhost:6333` in `backend/.env`:

   ```bash
   docker compose up -d qdrant
   ```

3. Sync the Python environment and start the API on port 8001:

   ```bash
   cd backend
   uv sync
   uv run python -m app.main
   ```

   Startup loads the configured local embedding model, connects to the configured Qdrant URL, and creates the collection/indexes if needed. Logs explicitly say whether Qdrant connected; if it is unavailable, the API still starts but vector operations return HTTP 503. On first startup, Sentence Transformers downloads `BAAI/bge-m3` (about 2.3 GB) and loads it once. `EMBEDDING_DEVICE=auto` selects CUDA when available and otherwise CPU; set `EMBEDDING_DEVICE=mps` only if your PyTorch/Metal setup handles embedding inference reliably. Docling's PDF pipeline defaults to CPU (`DOCLING_DEVICE=cpu`) to avoid Metal/MPS crashes on some macOS/PyTorch combinations.

4. In a separate terminal, install and start the frontend:

   ```bash
   cd frontend
   npm install
   cp .env.example .env
   npm run dev
   ```

   Open the Vite URL (normally `http://localhost:5173`). The frontend is configured to call `http://localhost:8001/api`; all API requests and PDF links use this same base URL.

   Verify the backend is the updated instance with `curl http://localhost:8001/api/health`. To ensure the port is free before starting it, stop any older backend process listening on 8001; do not run two backend instances against the same local Qdrant data directory.

The Compose service persists server-mode Qdrant data in `./data/qdrant`. With blank/unset `QDRANT_URL`, the backend uses local Qdrant at `backend/data/qdrant` and the `research_paper_chunks` collection (single backend process). If a server URL is configured but unreachable, the API still starts; vector operations return HTTP 503 rather than silently switching stores.

## Upload and verify

For a smoke test, upload a small research PDF or DOCX you have permission to use in **Paper library**, or from a chat's **Add papers** dialog. The library polls ingestion status. After the paper reaches Ready, copy its ID from the paper details API (`GET /api/papers`) and inspect the stored vectors:

```bash
cd backend
uv run python scripts/inspect_vectors.py --paper-id <paper-uuid>
```

The script reports the number of chunks, a sample payload, and the vector dimension (1024). Payloads include paper ID/title, filename, chunk index, section path, page numbers, chunk type, and chunk text. The `paper_id` payload field is indexed for fast chat-scoped retrieval.

## Chat retrieval

The chat page can search only papers assigned to that chat and marked **Ready**. Results are source chunks ranked by cosine similarity; the app does not generate answers.

```bash
curl -X POST http://localhost:8001/api/chats/<chat-uuid>/search \
  -H 'Content-Type: application/json' \
  -d '{"query":"How does the method handle long-range dependencies?","top_k":6}'
```

`top_k` is configurable with `RETRIEVAL_TOP_K` (default 6, allowed 1–20). Optionally send `"paper_ids":["<paper-uuid>"]` to narrow the search; the backend intersects these IDs with that chat's ready papers. Empty/overlong queries are rejected, and chats without ready papers return HTTP 400. If Qdrant is unavailable, search returns HTTP 503.

Inspect stored chunk metadata with pagination:

```bash
curl 'http://localhost:8001/api/papers/<paper-uuid>/chunks?offset=0&limit=20'
```

## PDF passage viewer and highlights

Search results are grouped by paper. Selecting a passage opens the PDF in the chat and jumps to its page. Docling provenance boxes are normalized to top-left page fractions and saved with each vector; adjacent boxes are merged for cleaner highlights. Results without usable boxes use PDF text matching as a fallback, and otherwise show an “Exact location unavailable” notice. The viewer supports match navigation, zoom, fit-width, fullscreen, and session-only per-chat position restoration.

The original PDF is served from `GET /api/papers/{paper_id}/file` with byte-range support. Page dimensions and rotation metadata are available at `GET /api/papers/{paper_id}/pages`. The search response includes normalized `highlights`, `chunk_id`, `file_url`, and paper-group summaries.

DOCX files are retained alongside a PDF generated by LibreOffice; Docling parses that PDF so its page coordinates match the viewer. Install LibreOffice and ensure `soffice` is available on `PATH` before uploading DOCX files:

- macOS: `brew install --cask libreoffice`
- Debian/Ubuntu: `sudo apt install libreoffice`
- Windows: install LibreOffice and add its program directory (containing `soffice.exe`) to `PATH`.

If conversion is unavailable, the paper is marked failed with an installation/PATH message. After installing LibreOffice, reindex it without uploading it again:

```bash
curl -X POST http://localhost:8001/api/papers/<paper-uuid>/reindex
```

Reindex all library papers with:

```bash
cd backend
uv run python scripts/reindex_all.py
```

Reindexing removes that paper's old vectors before regenerating chunks with schema version 2 and highlight metadata. PDF page rotation is accounted for for right-angle rotations (0°, 90°, 180°, 270°); other rotation angles do not produce normalized boxes. OCR-derived positions are supported, but their alignment depends on scan quality and OCR accuracy. The viewer renders only the current page rather than a continuous virtualized document.

## Tests

```bash
cd backend
uv run pytest
```

The tests cover chunk metadata/shape, BOTTOMLEFT/TOPLEFT box normalization and rotation, adjacent-box merging, DOCX conversion errors, byte-range file responses, chat-paper link behavior, file/database/vector deletion, chat-to-chat retrieval isolation, unassignment, request validation, and no-ready-paper errors.

## Ingestion notes and scope

- **Hybrid chunking is the default:** Docling's `HybridChunker` preserves section/table structure and page provenance while enforcing a BGE-M3-tokenizer budget (512 tokens, peer merging enabled). Set `CHUNKING_STRATEGY=recursive` to use the Markdown recursive-splitter fallback directly.
- Scanned PDFs use Docling's standard OCR-capable PDF pipeline. Files with no readable extracted text are marked failed with an error message.
- Duplicate file content (SHA-256) reuses the existing paper; it is not embedded twice.
- A chat only stores links to library papers. Unlinking never deletes vectors; deleting a library paper removes its source, links, metadata row, and vectors.
- Search is isolated in `app.services.retrieval_service.RetrievalService.search`; Qdrant operations are contained in `app.services.vectorstore.VectorStoreService`, keeping room for later hybrid retrieval, reranking, or answer generation. No LLM is used here.
