import { createSseParser } from '../lib/sse'
import type {
  ApiErrorBody,
  AssistantConfig,
  BusinessProfile,
  ChatStreamEvent,
  ChatTurnRequest,
  Conversation,
  ConversationDetail,
  ChunkList,
  DocumentDetail,
  DocumentInfo,
  DocumentList,
  DocumentIndexing,
  DocumentStatus,
  EmbeddingModel,
  HealthResponse,
  KnowledgeSettings,
  KnowledgeStatus,
  SearchRequest,
  SearchResponse,
} from './types'

const API_BASE = '/api/v1'

export class ApiError extends Error {
  readonly code: string
  readonly retryable: boolean
  readonly details: Record<string, unknown>

  constructor(code: string, message: string, retryable: boolean, details: Record<string, unknown> = {}) {
    super(message)
    this.code = code
    this.retryable = retryable
    this.details = details
  }
}

/** An ApiError from an error response: the error envelope if present, else by status. */
function fromErrorBody(status: number, body: unknown): ApiError {
  const error = (body as Partial<ApiErrorBody> | null)?.error
  if (error) return new ApiError(error.code, error.message, error.retryable, error.details)
  if (status === 422) {
    return new ApiError('invalid_request', 'The request was rejected as invalid.', false)
  }
  return new ApiError('http_error', `The server responded with an error (${status}).`, status >= 500)
}

async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    // Not a JSON error envelope (e.g. a proxy failure).
  }
  return fromErrorBody(response.status, body)
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, init)
  } catch (err) {
    if (init.signal?.aborted) throw err
    throw new ApiError('network_error', 'Could not reach the LocalMind server.', true)
  }
  if (!response.ok) throw await toApiError(response)
  return (await response.json()) as T
}

async function requestNoContent(path: string, init: RequestInit): Promise<void> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, init)
  } catch {
    throw new ApiError('network_error', 'Could not reach the LocalMind server.', true)
  }
  if (!response.ok) throw await toApiError(response)
}

function putJson<T>(path: string, body: T): Promise<T> {
  return requestJson<T>(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>('/health', { signal })
}

export function getBusinessProfile(signal?: AbortSignal): Promise<BusinessProfile> {
  return requestJson<BusinessProfile>('/business-profile', { signal })
}

export function saveBusinessProfile(profile: BusinessProfile): Promise<BusinessProfile> {
  return putJson('/business-profile', profile)
}

export function getAssistantConfig(signal?: AbortSignal): Promise<AssistantConfig> {
  return requestJson<AssistantConfig>('/assistant', { signal })
}

export function saveAssistantConfig(config: AssistantConfig): Promise<AssistantConfig> {
  return putJson('/assistant', config)
}

export interface DocumentQuery {
  q?: string
  status?: DocumentStatus
  offset?: number
  limit?: number
}

export function listDocuments(query: DocumentQuery = {}, signal?: AbortSignal): Promise<DocumentList> {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== '') params.set(key, String(value))
  }
  const search = params.toString()
  return requestJson<DocumentList>(`/documents${search ? `?${search}` : ''}`, { signal })
}

export function getDocument(id: string, signal?: AbortSignal): Promise<DocumentDetail> {
  return requestJson<DocumentDetail>(`/documents/${encodeURIComponent(id)}`, { signal })
}

export function getDocumentChunks(
  id: string,
  offset: number,
  limit: number,
  signal?: AbortSignal,
): Promise<ChunkList> {
  return requestJson<ChunkList>(`/documents/${encodeURIComponent(id)}/chunks?offset=${offset}&limit=${limit}`, {
    signal,
  })
}

export function retryDocument(id: string): Promise<DocumentInfo> {
  return requestJson<DocumentInfo>(`/documents/${encodeURIComponent(id)}/retry`, { method: 'POST' })
}

export function reprocessDocument(id: string): Promise<DocumentInfo> {
  return requestJson<DocumentInfo>(`/documents/${encodeURIComponent(id)}/reprocess`, { method: 'POST' })
}

export function deleteDocument(id: string): Promise<void> {
  return requestNoContent(`/documents/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

export function getKnowledgeSettings(signal?: AbortSignal): Promise<KnowledgeSettings> {
  return requestJson<KnowledgeSettings>('/assistant/knowledge', { signal })
}

export function saveKnowledgeSettings(settings: KnowledgeSettings): Promise<KnowledgeSettings> {
  return putJson('/assistant/knowledge', settings)
}

export async function listConversations(signal?: AbortSignal): Promise<Conversation[]> {
  const body = await requestJson<{ items: Conversation[] }>('/conversations?limit=100', { signal })
  return body.items
}

export function getConversation(id: string, signal?: AbortSignal): Promise<ConversationDetail> {
  return requestJson<ConversationDetail>(`/conversations/${encodeURIComponent(id)}`, { signal })
}

export function deleteConversation(id: string): Promise<void> {
  return requestNoContent(`/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' })
}

/** URL of a document's original file; PDFs open at `page`. */
export function documentFileUrl(documentId: string, page?: number | null): string {
  const url = `${API_BASE}/documents/${encodeURIComponent(documentId)}/file`
  return page ? `${url}#page=${page}` : url
}

export function getKnowledgeStatus(signal?: AbortSignal): Promise<KnowledgeStatus> {
  return requestJson<KnowledgeStatus>('/knowledge/status', { signal })
}

export async function getDocumentIndexing(ids: string[], signal?: AbortSignal): Promise<DocumentIndexing[]> {
  if (ids.length === 0) return []
  const params = new URLSearchParams(ids.map((id) => ['document_id', id]))
  const body = await requestJson<{ documents: DocumentIndexing[] }>(`/knowledge/indexing?${params.toString()}`, {
    signal,
  })
  return body.documents
}

export function searchKnowledge(request: SearchRequest, signal?: AbortSignal): Promise<SearchResponse> {
  return requestJson<SearchResponse>('/knowledge/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
    signal,
  })
}

export function downloadEmbeddingModel(): Promise<EmbeddingModel> {
  return requestJson<EmbeddingModel>('/embeddings/model/download', { method: 'POST' })
}

export function reindexDocument(id: string): Promise<void> {
  return requestNoContent(`/documents/${encodeURIComponent(id)}/reindex`, { method: 'POST' })
}

export function reindexKnowledge(rebuild: boolean): Promise<void> {
  return requestNoContent('/knowledge/reindex', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ rebuild }),
  })
}

/**
 * Upload one file as multipart field `file`. Uses XMLHttpRequest because fetch cannot report
 * upload progress. `onProgress` receives a fraction from 0 to 1.
 */
export function uploadDocument(
  file: File,
  onProgress: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<DocumentInfo> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${API_BASE}/documents`)
    xhr.responseType = 'json'
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total)
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        onProgress(1)
        resolve(xhr.response as DocumentInfo)
      } else {
        reject(fromErrorBody(xhr.status, xhr.response))
      }
    }
    xhr.onerror = () => reject(new ApiError('network_error', 'Could not reach the LocalMind server.', true))
    xhr.onabort = () => reject(new DOMException('Upload cancelled', 'AbortError'))
    signal?.addEventListener('abort', () => xhr.abort(), { once: true })
    const form = new FormData()
    form.append('file', file, file.name)
    xhr.send(form)
  })
}

/**
 * POST a chat request and invoke `onEvent` for each SSE event as it arrives.
 * Resolves when the stream ends; rejects with ApiError on HTTP-level failures and with an
 * AbortError DOMException if `signal` is aborted.
 */
export async function streamChat(
  request: ChatTurnRequest,
  onEvent: (event: ChatStreamEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  let response: Response
  try {
    response = await fetch(`${API_BASE}/chat/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify(request),
      signal,
    })
  } catch (err) {
    if (signal.aborted) throw err
    throw new ApiError('network_error', 'Could not reach the LocalMind server.', true)
  }
  if (!response.ok) throw await toApiError(response)
  if (!response.body) throw new ApiError('network_error', 'The response had no body.', true)

  const parser = createSseParser(({ event, data }) => {
    onEvent({ type: event, ...JSON.parse(data) } as ChatStreamEvent)
  })
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      parser.feed(value)
    }
  } catch (err) {
    if (signal.aborted) throw err
    throw new ApiError('connection_lost', 'The connection to the server was lost.', true)
  }
}
