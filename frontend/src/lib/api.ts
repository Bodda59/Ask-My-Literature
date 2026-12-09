export type PaperStatus = 'uploaded' | 'processing' | 'ready' | 'failed'

export interface Paper {
  id: string
  filename: string
  original_path: string
  file_type: 'pdf' | 'docx'
  title: string | null
  num_pages: number | null
  num_chunks: number
  status: PaperStatus
  error_message: string | null
  created_at: string
  chat_count: number
  added_at?: string
}

export interface Chat {
  id: string
  title: string
  created_at: string
  updated_at: string
  paper_count: number
}

export interface SearchResult {
  rank: number
  score: number
  chunk_id: string
  text: string
  paper_id: string
  paper_title: string
  filename: string
  section_path: string
  page_numbers: number[]
  chunk_type: 'text' | 'table'
  highlights: Highlight[]
  file_url: string
}

export interface Highlight {
  page: number
  x: number
  y: number
  w: number
  h: number
  l: number
  t: number
  r: number
  b: number
  coord_origin: 'BOTTOMLEFT' | 'TOPLEFT'
  source_boxes: Array<{
    l: number
    t: number
    r: number
    b: number
    coord_origin: 'BOTTOMLEFT' | 'TOPLEFT'
  }>
}

export interface SearchPaper {
  paper_id: string
  title: string
  best_score: number
  result_count: number
  chunk_ids: string[]
}

export interface PaperPageSize {
  page: number
  width: number
  height: number
  rotation: number
}

export interface ChatSearchResponse {
  query: string
  results: SearchResult[]
  papers: SearchPaper[]
  took_ms: number
}

type RawSearchResult = Partial<SearchResult> &
  Pick<SearchResult, 'paper_id' | 'score' | 'text' | 'filename'>

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8001/api'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body && !(init.body instanceof FormData)
        ? { 'Content-Type': 'application/json' }
        : {}),
      ...init?.headers,
    },
  })
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as
      | { detail?: string }
      | null
    throw new Error(payload?.detail ?? `Request failed (${response.status})`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

function upload<T>(
  path: string,
  files: File[],
  onProgress: (progress: number) => void,
): Promise<T> {
  return new Promise((resolve, reject) => {
    const body = new FormData()
    files.forEach((file) => body.append('files', file))
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${API_BASE}${path}`)
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100))
    }
    xhr.onerror = () => reject(new Error('Upload failed. Check your connection and try again.'))
    xhr.onload = () => {
      if (xhr.status < 200 || xhr.status >= 300) {
        let detail = `Upload failed (${xhr.status})`
        try {
          detail = JSON.parse(xhr.responseText).detail ?? detail
        } catch {
          // Use the status message when the server does not return JSON.
        }
        reject(new Error(detail))
        return
      }
      onProgress(100)
      resolve(JSON.parse(xhr.responseText) as T)
    }
    xhr.send(body)
  })
}

export const api = {
  papers: () => request<{ papers: Paper[] }>('/papers'),
  paper: (id: string) => request<Paper>(`/papers/${id}`),
  paperPages: (id: string) =>
    request<{ paper_id: string; page_count: number; pages: PaperPageSize[] }>(
      `/papers/${id}/pages`,
    ),
  paperFileUrl: (path: string) => new URL(path, API_BASE).toString(),
  uploadPapers: (files: File[], progress: (value: number) => void) =>
    upload<{ papers: Paper[] }>('/papers', files, progress),
  deletePaper: (id: string) => request<void>(`/papers/${id}`, { method: 'DELETE' }),
  chats: () => request<Chat[]>('/chats'),
  createChat: (title = 'New research chat') =>
    request<Chat>('/chats', { method: 'POST', body: JSON.stringify({ title }) }),
  renameChat: (id: string, title: string) =>
    request<Chat>(`/chats/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) }),
  deleteChat: (id: string) => request<void>(`/chats/${id}`, { method: 'DELETE' }),
  chatPapers: (id: string) => request<Paper[]>(`/chats/${id}/papers`),
  assignPapers: (id: string, paperIds: string[]) =>
    request<Paper[]>(`/chats/${id}/papers`, {
      method: 'POST',
      body: JSON.stringify({ paper_ids: paperIds }),
    }),
  unassignPaper: (chatId: string, paperId: string) =>
    request<void>(`/chats/${chatId}/papers/${paperId}`, { method: 'DELETE' }),
  uploadToChat: (id: string, files: File[], progress: (value: number) => void) =>
    upload<{ papers: Paper[] }>(`/chats/${id}/upload`, files, progress),
  searchChat: async (
    id: string,
    query: string,
    topK: number,
    paperIds?: string[],
  ): Promise<ChatSearchResponse> => {
    const response = await request<{
      query?: string
      results?: RawSearchResult[]
      papers?: SearchPaper[]
      took_ms?: number
    }>(`/chats/${id}/search`, {
      method: 'POST',
      body: JSON.stringify({
        query,
        top_k: topK,
        ...(paperIds === undefined ? {} : { paper_ids: paperIds }),
      }),
    })
    if (!Array.isArray(response.results)) {
      throw new Error('The search response is missing its results list. Restart the backend and try again.')
    }

    const results = response.results.map((result, index): SearchResult => ({
      rank: result.rank ?? index + 1,
      score: result.score,
      chunk_id: result.chunk_id ?? `${result.paper_id}-${result.rank ?? index + 1}`,
      text: result.text,
      paper_id: result.paper_id,
      paper_title: result.paper_title ?? result.paper_id,
      filename: result.filename,
      section_path: result.section_path ?? '',
      page_numbers: Array.isArray(result.page_numbers) ? result.page_numbers : [],
      chunk_type: result.chunk_type ?? 'text',
      highlights: Array.isArray(result.highlights) ? result.highlights : [],
      file_url: result.file_url ?? `/api/papers/${result.paper_id}/file`,
    }))

    const papers = Array.isArray(response.papers)
      ? response.papers
      : [...results.reduce((groups, result) => {
          const group = groups.get(result.paper_id)
          if (group) {
            group.best_score = Math.max(group.best_score, result.score)
            group.result_count += 1
            group.chunk_ids.push(result.chunk_id)
          } else {
            groups.set(result.paper_id, {
              paper_id: result.paper_id,
              title: result.paper_title,
              best_score: result.score,
              result_count: 1,
              chunk_ids: [result.chunk_id],
            })
          }
          return groups
        }, new Map<string, SearchPaper>()).values()]
          .sort((first, second) => second.best_score - first.best_score)

    if (
      !Array.isArray(response.papers)
      || response.results.some((result) => !result.chunk_id || !result.highlights || !result.file_url)
    ) {
      console.warn('Search API returned legacy results; using client-side grouping and PDF text matching.')
    }

    return {
      query: response.query ?? query,
      results,
      papers,
      took_ms: response.took_ms ?? 0,
    }
  },
}
