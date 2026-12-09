import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Download,
  Maximize2,
  Minimize2,
  Minus,
  Plus,
  X,
} from 'lucide-react'
import {
  GlobalWorkerOptions,
  getDocument,
  type PDFDocumentProxy,
  type PDFPageProxy,
} from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import type { SearchResult } from '../lib/api'
import './pdf-viewer.css'

GlobalWorkerOptions.workerSrc = workerUrl

export interface PdfViewerSession {
  paperId: string
  chunkId: string
  page: number
  scrollTop: number
}

interface PdfSearchViewerProps {
  paperId: string
  title: string
  filename: string
  fileUrl: string
  results: SearchResult[]
  initialSession?: PdfViewerSession
  onClose: () => void
  onSessionChange: (session: PdfViewerSession) => void
}

interface PixelRect {
  left: number
  top: number
  width: number
  height: number
}

type PdfTextItem = Extract<
  Awaited<ReturnType<PDFPageProxy['getTextContent']>>['items'][number],
  { str: string }
>

const firstPageOf = (result: SearchResult) =>
  result.highlights[0]?.page ?? result.page_numbers[0] ?? 1

export default function PdfSearchViewer({
  paperId,
  title,
  filename,
  fileUrl,
  results,
  initialSession,
  onClose,
  onSessionChange,
}: PdfSearchViewerProps) {
  const [document, setDocument] = useState<PDFDocumentProxy | null>(null)
  const [pageNumber, setPageNumber] = useState(initialSession?.page ?? firstPageOf(results[0]))
  const [selectedChunkId, setSelectedChunkId] = useState(
    initialSession?.chunkId ?? results[0].chunk_id,
  )
  const [loading, setLoading] = useState(true)
  const [pageLoading, setPageLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1)
  const [fitWidth, setFitWidth] = useState(true)
  const [fullscreen, setFullscreen] = useState(false)
  const [splitRatio, setSplitRatio] = useState(38)
  const [viewportSize, setViewportSize] = useState({ width: 0, height: 0 })
  const [pageViewport, setPageViewport] = useState<{ width: number; height: number } | null>(null)
  const [fallbackRects, setFallbackRects] = useState<Record<string, PixelRect[]>>({})
  const [fallbackFailed, setFallbackFailed] = useState<string[]>([])
  const [splitDragging, setSplitDragging] = useState(false)

  const splitRef = useRef<HTMLDivElement>(null)
  const pageContainerRef = useRef<HTMLDivElement>(null)
  const pageFrameRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const initialScrollRestored = useRef(false)

  const selectedIndex = Math.max(
    0,
    results.findIndex((result) => result.chunk_id === selectedChunkId),
  )
  const selectedResult = results[selectedIndex] ?? results[0]
  const resultsByPage = useMemo(
    () => results.filter((result) =>
      result.page_numbers.includes(pageNumber)
      || result.highlights.some((highlight) => highlight.page === pageNumber)
      || (!result.page_numbers.length && !result.highlights.length),
    ),
    [pageNumber, results],
  )

  const saveSession = useCallback(
    (nextPage: number, nextChunkId = selectedChunkId, scrollTop?: number) => {
      onSessionChange({
        paperId,
        chunkId: nextChunkId,
        page: nextPage,
        scrollTop: scrollTop ?? pageContainerRef.current?.scrollTop ?? 0,
      })
    },
    [onSessionChange, paperId, selectedChunkId],
  )

  useEffect(() => {
    let active = true
    const loadingTask = getDocument({ url: fileUrl })
    setLoading(true)
    setError(null)
    loadingTask.promise
      .then((loadedDocument) => {
        if (!active) {
          return
        }
        setDocument(loadedDocument)
        setLoading(false)
        setPageNumber((current) => Math.min(current, loadedDocument.numPages))
      })
      .catch((cause: unknown) => {
        if (!active) return
        setError(
          cause instanceof Error
            ? `Could not open this PDF: ${cause.message}`
            : 'Could not open this PDF. The file may be missing or unreadable.',
        )
        setLoading(false)
      })
    return () => {
      active = false
      void loadingTask.destroy()
    }
  }, [fileUrl])

  useEffect(() => {
    const container = pageContainerRef.current
    if (!container) return
    const observer = new ResizeObserver((entries) => {
      const bounds = entries[0]?.contentRect
      if (bounds) setViewportSize({ width: bounds.width, height: bounds.height })
    })
    observer.observe(container)
    return () => observer.disconnect()
  }, [document])

  useEffect(() => {
    if (!document || !canvasRef.current || !viewportSize.width) return
    let cancelled = false
    let renderTask: ReturnType<PDFPageProxy['render']> | undefined
    const renderPage = async () => {
      setPageLoading(true)
      setFallbackRects({})
      setFallbackFailed([])
      try {
        const page = await document.getPage(pageNumber)
        if (cancelled) return
        setPageViewport(null)
        setPageLoading(true)
        const unscaledViewport = page.getViewport({ scale: 1 })
        const scale = fitWidth
          ? Math.max(0.35, (viewportSize.width - 44) / unscaledViewport.width)
          : zoom
        const viewport = page.getViewport({ scale })
        const canvas = canvasRef.current
        const context = canvas?.getContext('2d')
        if (!canvas || !context) throw new Error('The PDF canvas is unavailable')

        const outputScale = window.devicePixelRatio || 1
        canvas.width = Math.ceil(viewport.width * outputScale)
        canvas.height = Math.ceil(viewport.height * outputScale)
        canvas.style.width = `${viewport.width}px`
        canvas.style.height = `${viewport.height}px`
        renderTask = page.render({
          canvas,
          canvasContext: context,
          viewport,
          transform:
            outputScale === 1
              ? undefined
              : [outputScale, 0, 0, outputScale, 0, 0],
        })
        await renderTask.promise
        if (cancelled) return
        setPageViewport({ width: viewport.width, height: viewport.height })

        const textContent = await page.getTextContent()
        if (cancelled) return
        const pageTextItems = textContent.items.filter(
          (item): item is PdfTextItem => 'str' in item && Boolean(item.str),
        )
        const rects: Record<string, PixelRect[]> = {}
        const failed: string[] = []
        for (const result of resultsByPage) {
          if (result.highlights.some((highlight) => highlight.page === pageNumber)) continue
          const matches = findTextMatchRects(pageTextItems, result.text, viewport)
          if (matches.length) rects[result.chunk_id] = matches
          else failed.push(result.chunk_id)
        }
        setFallbackRects(rects)
        setFallbackFailed(failed)
        setPageLoading(false)
      } catch (cause) {
        if (cancelled) return
        if (cause instanceof Error && cause.name === 'RenderingCancelledException') return
        setError(
          cause instanceof Error ? `Could not render page ${pageNumber}: ${cause.message}` : 'Could not render this PDF page.',
        )
        setPageLoading(false)
      }
    }
    void renderPage()
    return () => {
      cancelled = true
      renderTask?.cancel()
    }
  }, [document, fitWidth, pageNumber, resultsByPage, viewportSize.width, zoom])

  useEffect(() => {
    if (!pageViewport || initialScrollRestored.current) return
    const container = pageContainerRef.current
    if (!container) return
    container.scrollTop = initialSession?.scrollTop ?? 0
    initialScrollRestored.current = true
  }, [initialSession?.scrollTop, pageViewport])

  useEffect(() => {
    if (results.some((result) => result.chunk_id === selectedChunkId)) return
    const firstResult = results[0]
    if (!firstResult) return
    const page = firstPageOf(firstResult)
    setSelectedChunkId(firstResult.chunk_id)
    setPageNumber(page)
    saveSession(page, firstResult.chunk_id, 0)
  }, [results, saveSession, selectedChunkId])

  useEffect(() => {
    if (!pageViewport) return
    const highlight = [...(pageFrameRef.current?.querySelectorAll<HTMLElement>('[data-chunk-id]') ?? [])]
      .find((element) => element.dataset.chunkId === selectedChunkId)
    highlight?.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' })
  }, [pageViewport, selectedChunkId, pageNumber])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLElement && ['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName)) {
        return
      }
      if (event.key === 'ArrowRight' || event.key.toLowerCase() === 'n') {
        event.preventDefault()
        selectMatch((selectedIndex + 1) % results.length)
      } else if (event.key === 'ArrowLeft' || event.key.toLowerCase() === 'p') {
        event.preventDefault()
        selectMatch((selectedIndex - 1 + results.length) % results.length)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  })

  useEffect(() => {
    if (!splitDragging) return
    const onMove = (event: PointerEvent) => {
      const bounds = splitRef.current?.getBoundingClientRect()
      if (!bounds || !bounds.width) return
      const percent = ((event.clientX - bounds.left) / bounds.width) * 100
      setSplitRatio(Math.min(58, Math.max(25, percent)))
    }
    const onUp = () => setSplitDragging(false)
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp, { once: true })
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
  }, [splitDragging])

  const selectMatch = (index: number) => {
    const result = results[index]
    if (!result) return
    const nextPage = firstPageOf(result)
    setSelectedChunkId(result.chunk_id)
    setPageNumber(nextPage)
    saveSession(nextPage, result.chunk_id, 0)
  }

  const changePage = (nextPage: number) => {
    if (!document || nextPage < 1 || nextPage > document.numPages) return
    setPageNumber(nextPage)
    saveSession(nextPage)
  }

  const handlePageScroll = () => {
    const scrollTop = pageContainerRef.current?.scrollTop ?? 0
    saveSession(pageNumber, selectedChunkId, scrollTop)
  }

  const handleHighlightClick = (result: SearchResult) => {
    setSelectedChunkId(result.chunk_id)
    saveSession(pageNumber, result.chunk_id)
  }

  const scorePercent = (score: number) => `${Math.round(Math.max(0, Math.min(1, score)) * 100)}%`

  return (
    <section className={`pdf-search-viewer ${fullscreen ? 'pdf-search-viewer-fullscreen' : ''}`}>
      <header className="pdf-viewer-heading">
        <div className="pdf-viewer-paper-title">
          <span className="pdf-viewer-file-mark">PDF</span>
          <div>
            <strong title={title}>{title || filename}</strong>
            <span>{filename} · {results.length} matching passages</span>
          </div>
        </div>
        <div className="pdf-viewer-heading-actions">
          <button type="button" className="viewer-icon-button" onClick={() => setFullscreen((value) => !value)} aria-label={fullscreen ? 'Exit full screen' : 'Full screen'}>
            {fullscreen ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
          </button>
          <button type="button" className="viewer-icon-button" onClick={onClose} aria-label="Close PDF viewer"><X size={17} /></button>
        </div>
      </header>

      <div
        className={`pdf-viewer-split ${splitDragging ? 'pdf-viewer-split-dragging' : ''}`}
        ref={splitRef}
        style={{ gridTemplateColumns: `minmax(220px, ${splitRatio}fr) 7px minmax(0, ${100 - splitRatio}fr)` }}
      >
        <aside className="pdf-match-list">
          <div className="pdf-match-list-heading">
            <div><span>SEARCH MATCHES</span><strong>{selectedIndex + 1} of {results.length}</strong></div>
            <div className="pdf-match-nav">
              <button type="button" onClick={() => selectMatch((selectedIndex - 1 + results.length) % results.length)} disabled={results.length < 2} aria-label="Previous match"><ArrowLeft size={14} /></button>
              <button type="button" onClick={() => selectMatch((selectedIndex + 1) % results.length)} disabled={results.length < 2} aria-label="Next match"><ArrowRight size={14} /></button>
            </div>
          </div>
          <div className="pdf-match-items">
            {results.map((result, index) => (
              <button
                type="button"
                key={result.chunk_id}
                className={`pdf-match-item ${selectedChunkId === result.chunk_id ? 'pdf-match-item-active' : ''}`}
                onClick={() => selectMatch(index)}
              >
                <span className="pdf-match-number">{index + 1}</span>
                <span className="pdf-match-copy">
                  <strong>{result.section_path || 'Document passage'}</strong>
                  <span>{result.page_numbers.length ? `Page${result.page_numbers.length > 1 ? 's' : ''} ${result.page_numbers.join(', ')}` : 'Page unavailable'} · {scorePercent(result.score)}</span>
                  <small>{result.text}</small>
                </span>
              </button>
            ))}
          </div>
        </aside>

        <div
          className="pdf-viewer-resize-handle"
          role="separator"
          aria-label="Resize results and PDF panels"
          aria-orientation="vertical"
          onPointerDown={(event) => {
            event.preventDefault()
            setSplitDragging(true)
          }}
        />

        <section className="pdf-document-panel">
          <div className="pdf-toolbar">
            <div className="pdf-toolbar-pages">
              <button type="button" className="viewer-icon-button" onClick={() => changePage(pageNumber - 1)} disabled={pageNumber <= 1} aria-label="Previous page"><ArrowUp size={15} /></button>
              <label>
                <span className="sr-only">Page number</span>
                <input
                  type="number"
                  min={1}
                  max={document?.numPages ?? 1}
                  value={pageNumber}
                  onChange={(event) => {
                    const value = Number(event.target.value)
                    if (Number.isInteger(value)) changePage(value)
                  }}
                  onBlur={(event) => {
                    const value = Number(event.target.value)
                    if (!Number.isInteger(value) || value < 1 || value > (document?.numPages ?? 1)) {
                      event.currentTarget.value = String(pageNumber)
                    }
                  }}
                />
              </label>
              <span>/ {document?.numPages ?? '—'}</span>
              <button type="button" className="viewer-icon-button" onClick={() => changePage(pageNumber + 1)} disabled={!document || pageNumber >= document.numPages} aria-label="Next page"><ArrowDown size={15} /></button>
            </div>
            <div className="pdf-toolbar-actions">
              <button type="button" className="viewer-icon-button" onClick={() => { setFitWidth(false); setZoom((value) => Math.max(0.5, value - 0.15)) }} aria-label="Zoom out"><Minus size={15} /></button>
              <button type="button" className={`viewer-fit-button ${fitWidth ? 'viewer-fit-active' : ''}`} onClick={() => setFitWidth((value) => !value)}>{fitWidth ? 'Fit width' : `${Math.round(zoom * 100)}%`}</button>
              <button type="button" className="viewer-icon-button" onClick={() => { setFitWidth(false); setZoom((value) => Math.min(2.5, value + 0.15)) }} aria-label="Zoom in"><Plus size={15} /></button>
              <a className="viewer-icon-button" href={fileUrl} download={`${filename.replace(/\.[^.]+$/, '')}.pdf`} aria-label="Download PDF"><Download size={15} /></a>
            </div>
          </div>

          <div className="pdf-page-scroll" ref={pageContainerRef} onScroll={handlePageScroll}>
            {loading || pageLoading ? <div className="pdf-loading-skeleton"><span /><i /><i /><i /><i /></div> : null}
            {error ? (
              <div className="pdf-viewer-error">
                <strong>PDF unavailable</strong>
                <span>{error}</span>
                <button type="button" onClick={onClose}>Close viewer</button>
              </div>
            ) : null}
            {!error && document ? (
              <div
                className="pdf-page-frame"
                ref={pageFrameRef}
                style={pageViewport ? { width: pageViewport.width, height: pageViewport.height } : undefined}
              >
                <canvas ref={canvasRef} className="pdf-page-canvas" />
                {pageViewport && resultsByPage.flatMap((result) => {
                  const exactBoxes = result.highlights.filter((highlight) => highlight.page === pageNumber)
                  const textRects = fallbackRects[result.chunk_id] ?? []
                  const isActive = result.chunk_id === selectedChunkId
                  if (exactBoxes.length) {
                    return exactBoxes.map((box, index) => (
                      <button
                        type="button"
                        key={`${result.chunk_id}-${box.page}-${index}`}
                        data-chunk-id={result.chunk_id}
                        className={`pdf-highlight ${isActive ? 'pdf-highlight-active' : 'pdf-highlight-other'}`}
                        style={{
                          left: `${box.x * 100}%`,
                          top: `${box.y * 100}%`,
                          width: `${box.w * 100}%`,
                          height: `${box.h * 100}%`,
                        }}
                        title={`${result.paper_title} · page ${box.page}`}
                        aria-label={`Select passage ${result.rank} on page ${box.page}`}
                        onClick={() => handleHighlightClick(result)}
                      />
                    ))
                  }
                  return textRects.map((rect, index) => (
                    <button
                      type="button"
                      key={`${result.chunk_id}-text-${index}`}
                      data-chunk-id={result.chunk_id}
                      className={`pdf-highlight pdf-highlight-text ${isActive ? 'pdf-highlight-active' : 'pdf-highlight-other'}`}
                      style={{
                        left: rect.left,
                        top: rect.top,
                        width: rect.width,
                        height: rect.height,
                      }}
                      title={`Text match · page ${pageNumber}`}
                      aria-label={`Select passage ${result.rank} on page ${pageNumber}`}
                      onClick={() => handleHighlightClick(result)}
                    />
                  ))
                })}
              </div>
            ) : null}
            {!error && !loading && selectedResult && fallbackFailed.includes(selectedResult.chunk_id)
              && !selectedResult.highlights.some((highlight) => highlight.page === pageNumber) ? (
                <div className="pdf-location-notice">Exact location unavailable on this page.</div>
              ) : null}
          </div>
        </section>
      </div>

      <footer className="pdf-viewer-footer">
        <span>Use ← / → or P / N to move between passages</span>
        <span>{results.length ? `${selectedIndex + 1} of ${results.length} matches in this paper` : 'No matches'}</span>
      </footer>
    </section>
  )
}

function findTextMatchRects(
  items: PdfTextItem[],
  chunkText: string,
  viewport: ReturnType<PDFPageProxy['getViewport']>,
): PixelRect[] {
  const flatCharacters: string[] = []
  const owners: number[] = []
  items.forEach((item, index) => {
    const normalized = item.str.replace(/\s+/g, ' ').trim().toLowerCase()
    if (!normalized) return
    if (flatCharacters.length) {
      flatCharacters.push(' ')
      owners.push(-1)
    }
    for (const character of normalized) {
      flatCharacters.push(character)
      owners.push(index)
    }
  })
  const flatText = flatCharacters.join('')
  const targetText = chunkText.split(/\n\s*\n/).at(-1) ?? chunkText
  const normalizedTarget = targetText.replace(/\s+/g, ' ').trim().toLowerCase()
  const words = normalizedTarget.split(' ')
  const needles = [
    normalizedTarget.slice(0, 160),
    words.slice(0, 16).join(' '),
    words.slice(0, 10).join(' '),
  ].filter((value, index, all) => value.length >= 24 && all.indexOf(value) === index)
  const match = needles
    .map((needle) => ({ needle, index: flatText.indexOf(needle) }))
    .find((candidate) => candidate.index >= 0)
  if (!match) return []

  const matchStart = match.index
  const matchEnd = Math.min(flatText.length, matchStart + match.needle.length)
  const itemIndexes = new Set(
    owners.slice(matchStart, matchEnd).filter((index) => index >= 0),
  )
  return [...itemIndexes]
    .map((index) => textItemRect(items[index], viewport))
    .filter((rect): rect is PixelRect => rect !== null)
}

function textItemRect(
  item: PdfTextItem,
  viewport: ReturnType<PDFPageProxy['getViewport']>,
): PixelRect | null {
  const [, , c, d, x, baselineY] = item.transform
  const height = item.height || Math.hypot(c, d)
  const [x1, y1] = viewport.convertToViewportPoint(x, baselineY - height)
  const [x2, y2] = viewport.convertToViewportPoint(x + item.width, baselineY)
  const rect = {
    left: Math.min(x1, x2),
    top: Math.min(y1, y2),
    width: Math.abs(x2 - x1),
    height: Math.abs(y2 - y1),
  }
  return Object.values(rect).every(Number.isFinite) && rect.width > 0 && rect.height > 0
    ? rect
    : null
}
