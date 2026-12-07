// Typed client for the DocSage API.

export interface Provider { id: string; label: string; available: boolean }
export interface Health {
  ok: boolean; embeddings: boolean; embed_model: string; demo: boolean; max_crawl_pages: number
  protected: number[]; providers: Provider[]; default_provider: string
}
export interface Collection { id: number; name: string; created_at: number; documents?: number; chunks?: number }
export interface DocumentRow { id: number; url: string; title: string; chunks: number }
export interface Job {
  id: number; source: string; status: 'queued' | 'running' | 'done' | 'failed'
  pages_done: number; chunks_done: number; message: string; created_at: number
}
export interface CollectionDetail extends Omit<Collection, 'documents' | 'chunks'> { documents: DocumentRow[]; jobs: Job[] }
export interface Source {
  n: number; url: string; title: string; heading: string; text: string
  score: number; dense_rank: number | null; keyword_rank: number | null
}
export interface ChatTurn { role: 'user' | 'assistant'; content: string }
export interface TestItem { question: string; expected_url: string; source_heading?: string }
export interface EvalResult {
  k: number; n: number
  summary: Record<'dense' | 'keyword' | 'hybrid', { hit_rate: number; mrr: number }>
  rows: { question: string; expected_url: string; ranks: Record<string, number | null> }[]
}

/** API origin: empty when the API serves the page itself, or set in public/config.js (e.g. a Render URL). */
export const API_BASE = (typeof window !== 'undefined' ? window.DOCSAGE_API ?? '' : '').replace(/\/+$/, '')

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}/api${path}`, init)
  if (!res.ok) {
    let detail = res.statusText
    try { detail = (await res.json()).detail ?? detail } catch { /* not JSON */ }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  return res.status === 204 ? (undefined as T) : res.json()
}

const json = (body: unknown): RequestInit => ({
  method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
})

export const api = {
  health: () => request<Health>('/health'),
  collections: () => request<Collection[]>('/collections'),
  createCollection: (name: string) => request<Collection>('/collections', json({ name })),
  collection: (id: number) => request<CollectionDetail>(`/collections/${id}`),
  deleteCollection: (id: number) => request<void>(`/collections/${id}`, { method: 'DELETE' }),
  crawl: (id: number, url: string, maxPages: number) =>
    request<{ job_id: number }>(`/collections/${id}/crawl`, json({ url, max_pages: maxPages })),
  upload: (id: number, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<{ job_id: number }>(`/collections/${id}/upload`, { method: 'POST', body: form })
  },
  generateTestset: (id: number, n: number, provider: string) =>
    request<TestItem[]>(`/collections/${id}/eval/generate?n=${n}&provider=${provider}`, { method: 'POST' }),
  runEval: (id: number, testset: TestItem[], k: number) =>
    request<EvalResult>(`/collections/${id}/eval/run`, json({ testset, k })),
}

export type ChatEvent =
  | { type: 'sources'; sources: Source[] }
  | { type: 'token'; text: string }
  | { type: 'done' }
  | { type: 'error'; message: string }

/** Parse a Server-Sent Events stream into ChatEvents. Exported for unit tests. */
export function parseSSE(buffer: string): { events: ChatEvent[]; rest: string } {
  const events: ChatEvent[] = []
  const parts = buffer.split('\n\n')
  const rest = parts.pop() ?? ''
  for (const part of parts) {
    const line = part.split('\n').find((l) => l.startsWith('data: '))
    if (line) events.push(JSON.parse(line.slice(6)))
  }
  return { events, rest }
}

export async function* streamChat(
  id: number, question: string, history: ChatTurn[], provider: string, signal?: AbortSignal,
): AsyncGenerator<ChatEvent> {
  const res = await fetch(`${API_BASE}/api/collections/${id}/chat`, { ...json({ question, history, provider }), signal })
  if (!res.ok || !res.body) {
    let detail = `Chat failed (${res.status})`
    try { detail = (await res.json()).detail ?? detail } catch { /* not JSON */ }
    throw new Error(detail)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const { events, rest } = parseSSE(buffer)
    buffer = rest
    yield* events
  }
}
