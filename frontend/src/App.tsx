import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { DragEvent, FormEvent } from 'react'
import {
  BookOpen,
  BookOpenCheck,
  ArrowRight,
  Check,
  ChevronDown,
  CircleHelp,
  FileText,
  FileUp,
  FileWarning,
  Library,
  LoaderCircle,
  MessageSquareText,
  Moon,
  MoreHorizontal,
  Pencil,
  Plus,
  Search,
  Sparkles,
  Sun,
  Trash2,
  UploadCloud,
  X,
} from 'lucide-react'
import {
  api,
  type Chat,
  type ChatSearchResponse,
  type Paper,
  type PaperStatus,
  type SearchPaper,
  type SearchResult,
} from './lib/api'
import type { PdfViewerSession } from './components/PdfSearchViewer'

const PdfSearchViewer = lazy(() => import('./components/PdfSearchViewer'))

type Page = 'library' | 'chat'
type ConfirmDialog = {
  title: string
  description: string
  confirmLabel: string
  action: () => Promise<void>
}
type SearchHistoryEntry = ChatSearchResponse & {
  id: string
  top_k: number
  paper_ids?: string[]
}

const formatDate = (value: string) =>
  new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', year: 'numeric' }).format(
    new Date(value),
  )

function App() {
  const [papers, setPapers] = useState<Paper[]>([])
  const [chats, setChats] = useState<Chat[]>([])
  const [activeChatId, setActiveChatId] = useState<string | null>(null)
  const [assigned, setAssigned] = useState<Paper[]>([])
  const [page, setPage] = useState<Page>('library')
  const [theme, setTheme] = useState<'light' | 'dark'>(() =>
    localStorage.getItem('research-theme') === 'dark' ? 'dark' : 'light',
  )
  const [toast, setToast] = useState<string | null>(null)
  const [librarySearch, setLibrarySearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<'all' | PaperStatus>('all')
  const [dragging, setDragging] = useState(false)
  const [uploadProgress, setUploadProgress] = useState<number | null>(null)
  const [uploadFiles, setUploadFiles] = useState<File[]>([])
  const [modalOpen, setModalOpen] = useState(false)
  const [modalSearch, setModalSearch] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [renaming, setRenaming] = useState(false)
  const [titleDraft, setTitleDraft] = useState('')
  const [confirmDialog, setConfirmDialog] = useState<ConfirmDialog | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [searchQuery, setSearchQuery] = useState('')
  const [searchTopK, setSearchTopK] = useState(6)
  const [searching, setSearching] = useState(false)
  const [paperFilters, setPaperFilters] = useState<Record<string, string[]>>({})
  const [searchResults, setSearchResults] = useState<Record<string, SearchHistoryEntry>>({})
  const [searchHistory, setSearchHistory] = useState<Record<string, SearchHistoryEntry[]>>({})
  const [expandedResults, setExpandedResults] = useState<string[]>([])
  const [viewerSessions, setViewerSessions] = useState<Record<string, PdfViewerSession>>({})
  const [viewerOpen, setViewerOpen] = useState<Record<string, boolean>>({})
  const fileInput = useRef<HTMLInputElement>(null)
  const chatUploadInput = useRef<HTMLInputElement>(null)

  const activeChat = chats.find((chat) => chat.id === activeChatId) ?? null
  const readyAssigned = assigned.filter((paper) => paper.status === 'ready')
  const activePaperFilter = activeChatId ? paperFilters[activeChatId] : undefined
  const activeSearch = activeChatId ? searchResults[activeChatId] : undefined
  const activeViewer =
    activeChatId && viewerOpen[activeChatId] ? viewerSessions[activeChatId] : undefined
  const notify = useCallback((message: string) => {
    setToast(message)
    window.setTimeout(() => setToast(null), 3200)
  }, [])

  const refresh = useCallback(async () => {
    try {
      const [paperResponse, chatResponse] = await Promise.all([api.papers(), api.chats()])
      setPapers(paperResponse.papers)
      setChats(chatResponse)
      if (activeChatId && chatResponse.some((chat) => chat.id === activeChatId)) {
        setAssigned(await api.chatPapers(activeChatId))
      } else {
        setAssigned([])
        if (activeChatId) setActiveChatId(null)
      }
      setErrorMessage(null)
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : 'Could not connect to the workspace')
    } finally {
      setIsLoading(false)
    }
  }, [activeChatId])

  useEffect(() => {
    void refresh()
    const interval = window.setInterval(() => void refresh(), 2500)
    return () => window.clearInterval(interval)
  }, [refresh])

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('research-theme', theme)
  }, [theme])

  const visiblePapers = useMemo(() => {
    const needle = librarySearch.trim().toLowerCase()
    return papers.filter((paper) => {
      const matchesSearch = !needle || `${paper.filename} ${paper.title ?? ''}`.toLowerCase().includes(needle)
      return matchesSearch && (statusFilter === 'all' || paper.status === statusFilter)
    })
  }, [papers, librarySearch, statusFilter])

  const readyCount = papers.filter((paper) => paper.status === 'ready').length
  const processingCount = papers.filter(
    (paper) => paper.status === 'processing' || paper.status === 'uploaded',
  ).length
  const filteredModalPapers = papers.filter((paper) =>
    `${paper.filename} ${paper.title ?? ''}`.toLowerCase().includes(modalSearch.toLowerCase()),
  )

  const handleUpload = async (files: File[], chatId?: string) => {
    if (!files.length) return
    setUploadFiles(files)
    setUploadProgress(0)
    try {
      if (chatId) await api.uploadToChat(chatId, files, setUploadProgress)
      else await api.uploadPapers(files, setUploadProgress)
      await refresh()
      notify(`${files.length} ${files.length === 1 ? 'paper' : 'papers'} added to your library`)
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Upload failed')
    } finally {
      window.setTimeout(() => {
        setUploadProgress(null)
        setUploadFiles([])
      }, 700)
    }
  }

  const createChat = async () => {
    try {
      const chat = await api.createChat()
      setChats((current) => [chat, ...current])
      setActiveChatId(chat.id)
      setPage('chat')
      setAssigned([])
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Could not create chat')
    }
  }

  const saveTitle = async () => {
    if (!activeChat || !titleDraft.trim()) {
      setRenaming(false)
      return
    }
    try {
      const updated = await api.renameChat(activeChat.id, titleDraft.trim())
      setChats((current) => current.map((chat) => (chat.id === updated.id ? updated : chat)))
      setRenaming(false)
      notify('Chat renamed')
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Could not rename chat')
    }
  }

  const requestDeleteChat = (chat: Chat) =>
    setConfirmDialog({
      title: 'Delete this chat?',
      description: 'This removes the chat and its paper links. Papers stay safely in your library.',
      confirmLabel: 'Delete chat',
      action: async () => {
        await api.deleteChat(chat.id)
        if (activeChatId === chat.id) {
          setActiveChatId(null)
          setAssigned([])
          setPage('library')
        }
        await refresh()
        notify('Chat deleted')
      },
    })

  const requestDeletePaper = (paper: Paper) =>
    setConfirmDialog({
      title: 'Delete paper from library?',
      description: 'This permanently removes the source file, its vectors, and every chat link.',
      confirmLabel: 'Delete paper',
      action: async () => {
        await api.deletePaper(paper.id)
        await refresh()
        notify('Paper and its vectors deleted')
      },
    })

  const addSelectedPapers = async () => {
    if (!activeChat || !selectedIds.length) return
    try {
      await api.assignPapers(activeChat.id, selectedIds)
      await refresh()
      setModalOpen(false)
      setSelectedIds([])
      setModalSearch('')
      notify(`${selectedIds.length} ${selectedIds.length === 1 ? 'paper' : 'papers'} added to chat`)
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Could not add papers')
    }
  }

  const unassignPaper = async (paper: Paper) => {
    if (!activeChat) return
    try {
      await api.unassignPaper(activeChat.id, paper.id)
      await refresh()
      notify('Paper removed from this chat')
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Could not remove paper')
    }
  }

  const togglePaperFilter = (paperId: string) => {
    if (!activeChatId) return
    const current = activePaperFilter ?? readyAssigned.map((paper) => paper.id)
    const next = current.includes(paperId)
      ? current.filter((id) => id !== paperId)
      : [...current, paperId]
    setPaperFilters((filters) => ({ ...filters, [activeChatId]: next }))
  }

  const runSearch = async (event?: FormEvent<HTMLFormElement>, previousQuery?: string) => {
    event?.preventDefault()
    if (!activeChatId) return
    const query = (previousQuery ?? searchQuery).trim()
    if (!query) {
      notify('Enter a question or phrase to search your papers')
      return
    }
    if (!readyAssigned.length) {
      notify('Add a ready paper to this chat before searching')
      return
    }
    if (activePaperFilter !== undefined && activePaperFilter.length === 0) {
      notify('Select at least one paper to search')
      return
    }
    setSearching(true)
    try {
      const response = await api.searchChat(
        activeChatId,
        query,
        searchTopK,
        activePaperFilter,
      )
      const historyEntry: SearchHistoryEntry = {
        ...response,
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        top_k: searchTopK,
        paper_ids: activePaperFilter,
      }
      setSearchResults((current) => ({ ...current, [activeChatId]: historyEntry }))
      setSearchHistory((current) => ({
        ...current,
        [activeChatId]: [historyEntry, ...(current[activeChatId] ?? [])].slice(0, 12),
      }))
      setSearchQuery(query)
      setExpandedResults([])
    } catch (error) {
      notify(error instanceof Error ? error.message : 'Search failed. Please try again.')
    } finally {
      setSearching(false)
    }
  }

  const restoreSearch = (entry: SearchHistoryEntry) => {
    if (!activeChatId) return
    setSearchQuery(entry.query)
    setSearchTopK(entry.top_k)
    setPaperFilters((current) => {
      const next = { ...current }
      if (entry.paper_ids === undefined) delete next[activeChatId]
      else next[activeChatId] = entry.paper_ids
      return next
    })
    setSearchResults((current) => ({ ...current, [activeChatId]: entry }))
  }

  const openPdfViewer = (paperId: string, chunkId: string) => {
    if (!activeChatId || !activeSearch) return
    const result = activeSearch.results.find((item) => item.chunk_id === chunkId)
    if (!result) return
    const existing = viewerSessions[activeChatId]
    const page = result.highlights[0]?.page ?? result.page_numbers[0] ?? 1
    setViewerSessions((current) => ({
      ...current,
      [activeChatId]: {
        paperId,
        chunkId,
        page,
        scrollTop: existing?.paperId === paperId ? existing.scrollTop : 0,
      },
    }))
    setViewerOpen((current) => ({ ...current, [activeChatId]: true }))
  }

  const closePdfViewer = () => {
    if (!activeChatId) return
    setViewerOpen((current) => ({ ...current, [activeChatId]: false }))
  }

  const updateViewerSession = (session: PdfViewerSession) => {
    if (!activeChatId) return
    setViewerSessions((current) => ({ ...current, [activeChatId]: session }))
  }

  const toggleExpandedResult = (key: string) =>
    setExpandedResults((current) =>
      current.includes(key) ? current.filter((value) => value !== key) : [...current, key],
    )

  const beginRename = (chat: Chat) => {
    setActiveChatId(chat.id)
    setPage('chat')
    setTitleDraft(chat.title)
    setRenaming(true)
  }

  const submitConfirm = async () => {
    if (!confirmDialog) return
    setConfirming(true)
    try {
      await confirmDialog.action()
      setConfirmDialog(null)
    } catch (error) {
      notify(error instanceof Error ? error.message : 'The action could not be completed')
    } finally {
      setConfirming(false)
    }
  }

  const onDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault()
    setDragging(false)
    void handleUpload(Array.from(event.dataTransfer.files))
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <button className="brand" onClick={() => setPage('library')} aria-label="Open library">
          <span className="brand-mark"><BookOpenCheck size={20} /></span>
          <span className="brand-name">folio<span>.</span></span>
        </button>
        <button className="new-chat-button" onClick={() => void createChat()}>
          <Plus size={17} strokeWidth={2.2} /> New chat
          <span className="shortcut">⌘ K</span>
        </button>
        <div className="sidebar-label">WORKSPACE</div>
        <button
          className={`nav-link ${page === 'library' ? 'nav-active' : ''}`}
          onClick={() => setPage('library')}
        >
          <Library size={17} /> Paper library
          <span className="nav-count">{papers.length}</span>
        </button>
        <div className="sidebar-label chat-label">
          <span>YOUR CHATS</span>
          <span>{chats.length}</span>
        </div>
        <div className="chat-list">
          {chats.map((chat) => (
            <div
              key={chat.id}
              className={`chat-item ${activeChatId === chat.id && page === 'chat' ? 'chat-active' : ''}`}
              onClick={() => {
                setActiveChatId(chat.id)
                setPage('chat')
                setRenaming(false)
              }}
            >
              <MessageSquareText size={16} className="chat-item-icon" />
              <span className="chat-item-title">{chat.title}</span>
              <span className="chat-item-count">{chat.paper_count}</span>
              <div className="chat-actions">
                <button
                  title="Rename chat"
                  aria-label={`Rename ${chat.title}`}
                  onClick={(event) => {
                    event.stopPropagation()
                    beginRename(chat)
                  }}
                ><Pencil size={14} /></button>
                <button
                  title="Delete chat"
                  aria-label={`Delete ${chat.title}`}
                  onClick={(event) => {
                    event.stopPropagation()
                    requestDeleteChat(chat)
                  }}
                ><Trash2 size={14} /></button>
              </div>
            </div>
          ))}
          {!chats.length && isLoading ? <div className="chat-skeleton-list"><span /><span /><span /></div> : null}
          {!chats.length && !isLoading && <div className="sidebar-empty">Your research chats will show up here.</div>}
        </div>
        <div className="sidebar-bottom">
          <div className="help-card">
            <div className="help-icon"><Sparkles size={16} /></div>
            <div><strong>Research, organized.</strong><p>Your papers, always in context.</p></div>
          </div>
          <button className="profile-button" onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}>
            <span className="avatar">R</span>
            <span className="profile-name">Research workspace<small>Personal library</small></span>
            <MoreHorizontal size={18} />
          </button>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumbs">
            <span>Workspace</span><span className="crumb-slash">/</span>
            <strong>{page === 'library' ? 'Paper library' : activeChat?.title ?? 'Research chat'}</strong>
          </div>
          <div className="topbar-actions">
            <span className="model-indicator"><span className="status-dot" /> Local embeddings</span>
            <span className="topbar-divider" />
            <button
              className="icon-button theme-button"
              onClick={() => setTheme(theme === 'light' ? 'dark' : 'light')}
              aria-label={`Switch to ${theme === 'light' ? 'dark' : 'light'} mode`}
              title={`Switch to ${theme === 'light' ? 'dark' : 'light'} mode`}
            >{theme === 'light' ? <Moon size={18} /> : <Sun size={18} />}</button>
          </div>
        </header>

        {errorMessage && (
          <div className="connection-banner">
            <CircleHelp size={17} /> Can't reach the backend: {errorMessage}
            <button onClick={() => void refresh()}>Retry</button>
          </div>
        )}

        {page === 'library' ? (
          <section className="library-page" onDragOver={(event) => { event.preventDefault(); setDragging(true) }} onDragLeave={() => setDragging(false)} onDrop={onDrop}>
            <div className="page-heading">
              <div>
                <div className="eyebrow"><span className="eyebrow-line" /> YOUR KNOWLEDGE BASE</div>
                <h1>Your paper library<span>.</span></h1>
                <p className="page-subtitle">A home for the research that moves your work forward.</p>
              </div>
              <button className="primary-button" onClick={() => fileInput.current?.click()}><Plus size={17} /> Add papers</button>
              <input ref={fileInput} className="sr-only" type="file" accept=".pdf,.docx" multiple onChange={(event) => { void handleUpload(Array.from(event.target.files ?? [])); event.target.value = '' }} />
            </div>
            <div className="stats-grid">
              <div className="stat-card">
                <div className="stat-icon lavender"><Library size={18} /></div>
                <div><span className="stat-label">Total papers</span><strong>{papers.length}</strong></div>
                <span className="stat-caption">in your library</span>
              </div>
              <div className="stat-card">
                <div className="stat-icon mint"><Check size={18} /></div>
                <div><span className="stat-label">Ready to explore</span><strong>{readyCount}</strong></div>
                <span className="stat-caption">processed</span>
              </div>
              <div className="stat-card">
                <div className="stat-icon peach"><LoaderCircle size={18} /></div>
                <div><span className="stat-label">In progress</span><strong>{processingCount}</strong></div>
                <span className="stat-caption">being prepared</span>
              </div>
            </div>
            <button
              className={`dropzone ${dragging ? 'dropzone-active' : ''}`}
              onClick={() => fileInput.current?.click()}
              onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <span className="upload-symbol"><UploadCloud size={22} /></span>
              <span className="drop-copy"><strong>Drop your papers here, or <em>browse files</em></strong><small>PDF or DOCX · Up to 50 MB per file</small></span>
              <span className="dropzone-types"><span>PDF</span><span>DOCX</span></span>
            </button>
            {uploadProgress !== null && (
              <div className="upload-progress-card">
                <div className="upload-progress-icon"><FileUp size={18} /></div>
                <div className="upload-progress-copy"><strong>{uploadProgress === 100 ? 'Preparing your papers…' : `Uploading ${uploadFiles.length} ${uploadFiles.length === 1 ? 'paper' : 'papers'}`}</strong><span>{uploadFiles.map((file) => file.name).join(', ')}</span><div className="progress-track"><div style={{ width: `${uploadProgress}%` }} /></div></div>
                <span className="progress-percent">{uploadProgress}%</span>
              </div>
            )}
            <div className="library-toolbar">
              <div><h2>All papers <span className="count-pill">{papers.length}</span></h2><p>Manage the sources in your research workspace.</p></div>
              <div className="library-controls">
                <label className="search-field"><Search size={16} /><input value={librarySearch} onChange={(event) => setLibrarySearch(event.target.value)} placeholder="Search papers..." /><kbd>⌘ K</kbd></label>
                <label className="filter-select"><span className="sr-only">Filter papers by status</span><select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as 'all' | PaperStatus)}><option value="all">All status</option><option value="ready">Ready</option><option value="processing">Processing</option><option value="uploaded">Queued</option><option value="failed">Failed</option></select><ChevronDown size={14} /></label>
              </div>
            </div>
            <div className="paper-table-wrap">
              {visiblePapers.length ? (
                <table className="paper-table">
                  <thead><tr><th>Paper</th><th>Status</th><th>Pages</th><th>Chats</th><th>Added</th><th><span className="sr-only">Actions</span></th></tr></thead>
                  <tbody>{visiblePapers.map((paper) => <PaperRow key={paper.id} paper={paper} onDelete={() => requestDeletePaper(paper)} />)}</tbody>
                </table>
              ) : isLoading ? (
                <div className="table-skeleton">{[0, 1, 2, 3].map((row) => <div className="skeleton-row" key={row}><span /><div><i /><i /></div><b /><b /><b /></div>)}</div>
              ) : (
                <div className="empty-library">
                  <div className="empty-art"><BookOpen size={24} /></div>
                  <h3>{papers.length ? 'No papers match your search' : 'Your library is ready for its first paper'}</h3>
                  <p>{papers.length ? 'Try another title or status filter.' : 'Bring your research together. Add a PDF or DOCX to get started.'}</p>
                  {!papers.length && <button className="secondary-button" onClick={() => fileInput.current?.click()}><Plus size={16} /> Add your first paper</button>}
                </div>
              )}
            </div>
            <div className="library-footnote"><span><span className="tiny-check"><Check size={11} /></span> Papers are processed once and shared across chats</span><span>{readyCount} ready of {papers.length}</span></div>
          </section>
        ) : activeChat ? (
          <section className="chat-page">
            <div className="chat-workspace-header">
              <div>
                <div className="eyebrow"><span className="eyebrow-line" /> RESEARCH SPACE</div>
                <div className="chat-title-line">
                  {renaming ? (
                    <input className="chat-title-input" autoFocus value={titleDraft} onChange={(event) => setTitleDraft(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') void saveTitle(); if (event.key === 'Escape') setRenaming(false) }} onBlur={() => void saveTitle()} />
                  ) : <><h1>{activeChat.title}</h1><button className="edit-title" onClick={() => { setTitleDraft(activeChat.title); setRenaming(true) }} aria-label="Edit chat title"><Pencil size={15} /></button></>}
                </div>
                <p className="page-subtitle">A focused space for your sources and ideas.</p>
              </div>
              <div className="chat-header-meta"><span className="chat-paper-count"><BookOpen size={15} /> {assigned.length} {assigned.length === 1 ? 'paper' : 'papers'}</span><button className="icon-button" title="Delete chat" onClick={() => requestDeleteChat(activeChat)}><Trash2 size={16} /></button></div>
            </div>
            <div className="chat-layout">
              <div className="conversation-column">
                {activeViewer && activeSearch ? (
                  <Suspense fallback={<div className="pdf-viewer-lazy-skeleton" aria-label="Opening PDF"><span /><i /><i /><i /></div>}>
                    {(() => {
                      const paperResults = activeSearch.results.filter(
                        (result) => result.paper_id === activeViewer.paperId,
                      )
                      const firstResult = paperResults[0]
                      if (!firstResult) return null
                      return (
                        <PdfSearchViewer
                          key={`${activeChatId}-${activeViewer.paperId}`}
                          paperId={activeViewer.paperId}
                          title={firstResult.paper_title}
                          filename={firstResult.filename}
                          fileUrl={api.paperFileUrl(firstResult.file_url)}
                          results={paperResults}
                          initialSession={activeViewer}
                          onClose={closePdfViewer}
                          onSessionChange={updateViewerSession}
                        />
                      )
                    })()}
                  </Suspense>
                ) : (
                  <>
                    <div className={`conversation-canvas ${activeSearch ? 'has-search-results' : ''}`}>
                      {activeSearch ? (
                        <div className="search-response">
                          <div className="search-response-heading">
                            <div>
                              <span className="welcome-kicker">RETRIEVED FROM YOUR SOURCES</span>
                              <h2>Matches for “{activeSearch.query}”</h2>
                              <p>{activeSearch.results.length} passages across {activeSearch.papers.length} papers · {activeSearch.took_ms} ms</p>
                            </div>
                          </div>
                          {activeSearch.results.length ? (
                            <div className="search-paper-groups">
                              {activeSearch.papers.map((paper) => {
                                const paperResults = activeSearch.results.filter(
                                  (result) => result.paper_id === paper.paper_id,
                                )
                                if (!paperResults.length) return null
                                return (
                                  <SearchPaperGroup
                                    key={paper.paper_id}
                                    paper={paper}
                                    results={paperResults}
                                    expandedResults={expandedResults}
                                    onToggle={toggleExpandedResult}
                                    onOpen={(chunkId) => openPdfViewer(paper.paper_id, chunkId)}
                                  />
                                )
                              })}
                            </div>
                          ) : (
                            <div className="search-empty">
                              <Search size={20} />
                              <strong>No matching passages</strong>
                              <span>Try a different question or include more papers.</span>
                            </div>
                          )}
                        </div>
                      ) : (
                        <>
                          <div className="welcome-illustration">
                            <span className="orbit orbit-one" /><span className="orbit orbit-two" />
                            <div className="welcome-book"><BookOpenCheck size={30} /></div>
                            <span className="sparkle sparkle-a">✳</span><span className="sparkle sparkle-b">✦</span>
                          </div>
                          <span className="welcome-kicker">YOUR RESEARCH, IN CONTEXT</span>
                          <h2>Find the passages<br />that move your work forward.</h2>
                          <p>Search your assigned papers to find relevant chunks.<br />Results are retrieved directly from your sources.</p>
                          {!readyAssigned.length && <button className="secondary-button" onClick={() => setModalOpen(true)}><Plus size={16} /> Add ready papers to this chat</button>}
                          {!!readyAssigned.length && <div className="source-chips">{readyAssigned.slice(0, 3).map((paper) => <span key={paper.id}><FileText size={13} />{paper.filename}</span>)}{readyAssigned.length > 3 && <span>+{readyAssigned.length - 3} more</span>}</div>}
                        </>
                      )}
                      {searching && (
                        <div className="search-skeleton-list" aria-label="Searching papers">
                          {[0, 1, 2].map((item) => <div className="search-skeleton-card" key={item}><span /><div><i /><i /><i /></div></div>)}
                        </div>
                      )}
                    </div>
                    <div className="composer-wrap">
                  {!!readyAssigned.length && (
                    <div className="paper-filter-row">
                      <span className="paper-filter-label">Filter by paper</span>
                      <div className="paper-filter-chips">
                        {readyAssigned.map((paper) => {
                          const isSelected = activePaperFilter === undefined || activePaperFilter.includes(paper.id)
                          return <button key={paper.id} className={`paper-filter-chip ${isSelected ? 'paper-filter-chip-active' : ''}`} aria-pressed={isSelected} onClick={() => togglePaperFilter(paper.id)} title={paper.filename}><span className={`mini-file-dot dot-${paper.file_type}`} />{paper.filename}</button>
                        })}
                      </div>
                    </div>
                  )}
                  <form className="search-composer" onSubmit={(event) => void runSearch(event)}>
                    <Search size={17} className="composer-search-icon" />
                    <input
                      aria-label="Search papers"
                      value={searchQuery}
                      disabled={!readyAssigned.length}
                      onChange={(event) => setSearchQuery(event.target.value)}
                      placeholder={readyAssigned.length ? 'Ask a question about the papers in this chat…' : 'Add ready papers to this chat to search…'}
                    />
                    <label className="top-k-select"><span className="sr-only">Results count</span><select value={searchTopK} onChange={(event) => setSearchTopK(Number(event.target.value))}><option value={3}>3</option><option value={6}>6</option><option value={10}>10</option></select><span>results</span></label>
                    <button className="search-submit-button" type="submit" disabled={!readyAssigned.length || searching || (activePaperFilter !== undefined && !activePaperFilter.length)}><Search size={15} /><span>Search</span></button>
                  </form>
                  <div className="composer-note"><Sparkles size={12} /> Retrieves matching source passages only — no generated answers</div>
                    </div>
                  </>
                )}
              </div>
              <aside className="sources-panel">
                <div className="sources-heading"><div><h3>Chat sources</h3><span>{assigned.length} {assigned.length === 1 ? 'paper' : 'papers'}</span></div><button className="add-source-button" onClick={() => { setSelectedIds([]); setModalOpen(true) }}><Plus size={15} /> Add</button></div>
                {assigned.length ? (
                  <div className="source-list">{assigned.map((paper) => <div className="source-card" key={paper.id}><span className={`file-icon file-${paper.file_type}`}><FileText size={17} /></span><div className="source-card-info"><strong title={paper.filename}>{paper.filename}</strong><span>{paper.num_pages ? `${paper.num_pages} pages` : paper.status === 'ready' ? 'Pages unavailable' : 'Processing'}</span></div><button className="source-remove" title="Remove from this chat" aria-label={`Remove ${paper.filename} from chat`} onClick={() => void unassignPaper(paper)}><X size={15} /></button></div>)}</div>
                ) : <div className="sources-empty"><div className="sources-empty-icon"><FileUp size={19} /></div><strong>No sources yet</strong><p>Add papers from your library or upload a new one directly here.</p><button className="text-button" onClick={() => setModalOpen(true)}>Choose from library <span>→</span></button></div>}
                {!!(activeChatId && searchHistory[activeChatId]?.length) && (
                  <div className="search-history">
                    <div className="search-history-heading"><span>Recent searches</span><span>{searchHistory[activeChatId].length}</span></div>
                    {searchHistory[activeChatId].slice(0, 6).map((entry) => (
                      <button key={entry.id} className={`search-history-item ${activeSearch?.id === entry.id ? 'search-history-active' : ''}`} onClick={() => restoreSearch(entry)} title={entry.query}>
                        <Search size={12} /><span>{entry.query}</span><small>{entry.results.length}</small>
                      </button>
                    ))}
                  </div>
                )}
                <div className="sources-tip"><Sparkles size={14} /><p><strong>One shared library</strong><br />Papers are processed once, then linked to any chat.</p></div>
              </aside>
            </div>
          </section>
        ) : (
          <section className="no-chat-page"><div className="empty-art"><MessageSquareText size={24} /></div><h2>No chat selected</h2><p>Create a research chat to build a focused space for your papers.</p><button className="primary-button" onClick={() => void createChat()}><Plus size={16} /> New chat</button></section>
        )}
      </main>

      {modalOpen && activeChat && (
        <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setModalOpen(false) }}>
          <section className="add-modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">
            <div className="modal-heading"><div><span className="modal-icon"><Library size={18} /></span><div><h2 id="modal-title">Add papers</h2><p>Choose sources for <strong>{activeChat.title}</strong>.</p></div></div><button className="icon-button" onClick={() => setModalOpen(false)} aria-label="Close dialog"><X size={18} /></button></div>
            <label className="modal-search"><Search size={16} /><input autoFocus value={modalSearch} onChange={(event) => setModalSearch(event.target.value)} placeholder="Search your library..." /></label>
            <div className="modal-paper-list">
              {filteredModalPapers.length ? filteredModalPapers.map((paper) => {
                const alreadyAdded = assigned.some((item) => item.id === paper.id)
                const checked = selectedIds.includes(paper.id)
                return <button key={paper.id} className={`modal-paper ${checked ? 'modal-paper-selected' : ''} ${alreadyAdded ? 'modal-paper-disabled' : ''}`} disabled={alreadyAdded} onClick={() => setSelectedIds((current) => checked ? current.filter((id) => id !== paper.id) : [...current, paper.id])}>
                  <span className={`file-icon file-${paper.file_type}`}><FileText size={17} /></span><span className="modal-paper-info"><strong>{paper.filename}</strong><small>{paper.status === 'ready' ? `${paper.num_pages ?? '—'} pages · Ready` : paper.status === 'failed' ? 'Processing failed' : 'Processing paper'}</small></span>{alreadyAdded ? <span className="already-added"><Check size={14} /> Added</span> : <span className={`selection-check ${checked ? 'checked' : ''}`}>{checked && <Check size={13} />}</span>}
                </button>
              }) : <div className="modal-empty"><Library size={19} /><span>No papers found. Upload a PDF or DOCX to your library.</span></div>}
            </div>
            <div className="modal-upload-row"><span><FileUp size={15} /> Need another source?</span><button className="text-button" onClick={() => chatUploadInput.current?.click()}>Upload to this chat <span>→</span></button><input ref={chatUploadInput} className="sr-only" type="file" accept=".pdf,.docx" multiple onChange={(event) => { void handleUpload(Array.from(event.target.files ?? []), activeChat.id); event.target.value = ''; setModalOpen(false) }} /></div>
            <div className="modal-footer"><span>{selectedIds.length ? `${selectedIds.length} selected` : 'PDF and DOCX supported'}</span><div><button className="quiet-button" onClick={() => setModalOpen(false)}>Cancel</button><button className="primary-button" disabled={!selectedIds.length} onClick={() => void addSelectedPapers()}>Add to chat <Plus size={15} /></button></div></div>
          </section>
        </div>
      )}

      {confirmDialog && (
        <div className="modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget && !confirming) setConfirmDialog(null) }}>
          <section className="confirm-modal" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
            <div className="confirm-icon"><Trash2 size={19} /></div><button className="confirm-close" aria-label="Close dialog" onClick={() => setConfirmDialog(null)}><X size={17} /></button>
            <h2 id="confirm-title">{confirmDialog.title}</h2><p>{confirmDialog.description}</p>
            <div className="confirm-actions"><button className="quiet-button" onClick={() => setConfirmDialog(null)} disabled={confirming}>Cancel</button><button className="danger-button" onClick={() => void submitConfirm()} disabled={confirming}>{confirming ? <LoaderCircle className="spin" size={15} /> : <Trash2 size={15} />}{confirmDialog.confirmLabel}</button></div>
          </section>
        </div>
      )}

      {toast && <div className="toast"><span><Check size={14} /></span>{toast}</div>}
    </div>
  )
}

function PaperRow({ paper, onDelete }: { paper: Paper; onDelete: () => void }) {
  return <tr>
    <td><div className="paper-cell"><span className={`file-icon file-${paper.file_type}`}><FileText size={18} /></span><span className="paper-file-copy"><strong title={paper.filename}>{paper.filename}</strong><small>{paper.title && paper.title !== paper.filename.replace(/\.[^.]+$/, '') ? paper.title : paper.file_type.toUpperCase()}</small></span></div></td>
    <td><StatusBadge status={paper.status} error={paper.error_message} /></td>
    <td className="muted-cell">{paper.num_pages ?? '—'}</td>
    <td><span className="chat-use-count"><MessageSquareText size={14} />{paper.chat_count}</span></td>
    <td className="muted-cell">{formatDate(paper.created_at)}</td>
    <td><button className="row-action" title="Delete paper" aria-label={`Delete ${paper.filename}`} onClick={onDelete}><Trash2 size={15} /></button></td>
  </tr>
}

function SearchPaperGroup({
  paper,
  results,
  expandedResults,
  onToggle,
  onOpen,
}: {
  paper: SearchPaper
  results: SearchResult[]
  expandedResults: string[]
  onToggle: (key: string) => void
  onOpen: (chunkId: string) => void
}) {
  const topResult = results[0]
  if (!topResult) return null
  return (
    <section className="search-paper-group">
      <header className="search-paper-group-heading">
        <span className="file-icon file-pdf"><FileText size={17} /></span>
        <div className="search-paper-group-title">
          <strong title={paper.title}>{paper.title || topResult.filename}</strong>
          <span>{topResult.filename}</span>
        </div>
        <div className="search-paper-group-meta">
          <strong>{Math.round(paper.best_score * 100)}%</strong>
          <span>best match</span>
        </div>
      </header>
      <div className="search-paper-group-summary">
        <span>{paper.result_count} matching {paper.result_count === 1 ? 'passage' : 'passages'}</span>
        <button type="button" onClick={() => onOpen(topResult.chunk_id)}>
          View in PDF <ArrowRight size={13} />
        </button>
      </div>
      <div className="search-result-list">
        {results.map((result) => {
          const key = `${result.paper_id}-${result.chunk_id}`
          return (
            <SearchResultCard
              key={result.chunk_id}
              result={result}
              expanded={expandedResults.includes(key)}
              onToggle={() => onToggle(key)}
              onOpen={() => onOpen(result.chunk_id)}
            />
          )
        })}
      </div>
    </section>
  )
}

function SearchResultCard({
  result,
  expanded,
  onToggle,
  onOpen,
}: {
  result: SearchResult
  expanded: boolean
  onToggle: () => void
  onOpen: () => void
}) {
  const scorePercent = Math.min(100, Math.max(0, Math.round(result.score * 100)))
  const pageLabel = result.page_numbers.length
    ? `Page${result.page_numbers.length > 1 ? 's' : ''} ${result.page_numbers.join(', ')}`
    : 'Page unavailable'
  return (
    <article className="search-result-card">
      <div className="result-card-topline">
        <span className="result-rank">#{result.rank}</span>
        <div className="result-similarity" title={`Similarity score ${result.score.toFixed(3)}`}>
          <div className="similarity-track"><span style={{ width: `${scorePercent}%` }} /></div>
          <span>{scorePercent}% match</span>
        </div>
        <span className={`chunk-type-badge chunk-type-${result.chunk_type}`}>{result.chunk_type}</span>
      </div>
      <div className="result-paper-heading">
        <span className={`file-icon file-${result.filename.toLowerCase().endsWith('.docx') ? 'docx' : 'pdf'}`}><FileText size={16} /></span>
        <div><strong>{result.paper_title || result.filename}</strong><span>{result.filename}</span></div>
      </div>
      <div className="result-context">
        <span className="result-section-path">
          {(result.section_path || 'Document').split(' > ').map((part, index) => (
            <span key={`${part}-${index}`}>{index > 0 && <span className="section-separator">›</span>}{part}</span>
          ))}
        </span>
        <span className="result-page-label">{pageLabel}</span>
      </div>
      <p className={`result-chunk-text ${expanded ? 'result-chunk-expanded' : ''}`}>{result.text}</p>
      {result.text.length > 360 && <button className="show-more-button" onClick={onToggle}>{expanded ? 'Show less' : 'Show more'} <ChevronDown size={13} className={expanded ? 'chevron-up' : ''} /></button>}
      <button className="view-passage-button" type="button" onClick={onOpen}><FileText size={13} /> View in PDF</button>
    </article>
  )
}

function StatusBadge({ status, error }: { status: PaperStatus; error: string | null }) {
  const config = {
    uploaded: { label: 'Queued', icon: <LoaderCircle size={13} /> },
    processing: { label: 'Processing', icon: <LoaderCircle size={13} className="spin" /> },
    ready: { label: 'Ready', icon: <Check size={13} /> },
    failed: { label: 'Failed', icon: <FileWarning size={13} /> },
  }[status]
  return <span className={`status-badge status-${status}`} title={status === 'failed' ? error ?? 'Processing failed' : undefined}>{config.icon}{config.label}</span>
}

export default App
