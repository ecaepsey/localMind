// Mirrors the backend contracts in backend/src/localmind/modules/*/

export interface ApiErrorBody {
  error: { code: string; message: string; retryable: boolean; details?: Record<string, unknown> }
}

export interface HealthResponse {
  status: 'ok' | 'degraded'
  version: string
  components: {
    backend: { status: 'ok' | 'unavailable' }
    ai_runtime: { status: 'ok' | 'unavailable'; version: string | null; detail: string | null }
    active_model: { name: string; status: 'ok' | 'not_installed' | 'unknown' }
  }
}

// GET and PUT /business-profile. PUT is a full replacement: send every field.
export interface BusinessProfile {
  company_name: string
  industry: string
  description: string
  preferred_language: string
}

// GET and PUT /assistant. PUT is a full replacement: send every field.
export interface AssistantConfig {
  name: string
  system_prompt: string
  responsibilities: string[]
  response_rules: string[]
}

export interface ChatMessageIn {
  role: 'user' | 'assistant'
  content: string
}

export interface ChatStreamRequest {
  messages: ChatMessageIn[]
  model?: string
}

export type ChatStreamEvent =
  | { type: 'start'; id: string; model: string }
  | { type: 'thinking'; content: string }
  | { type: 'token'; content: string }
  | {
      type: 'done'
      finish_reason: 'stop' | 'length'
      usage: { prompt_tokens: number | null; completion_tokens: number | null }
      duration_ms: number
    }
  | { type: 'error'; code: string; message: string; retryable: boolean }

// Documents (backend/src/localmind/modules/documents/schemas.py)

export type DocumentStatus = 'uploaded' | 'processing' | 'processed' | 'failed'

export interface DocumentInfo {
  id: string
  filename: string
  mime_type: string
  file_size: number
  checksum: string
  status: DocumentStatus
  page_count: number | null
  chunk_count: number
  error_code: string | null
  error_message: string | null
  created_at: string
  updated_at: string
  processed_at: string | null
}

export interface DocumentDetail extends DocumentInfo {
  text_preview: string
}

export interface DocumentStats {
  total: number
  uploaded: number
  processing: number
  processed: number
  failed: number
}

export interface DocumentList {
  items: DocumentInfo[]
  total: number
  offset: number
  limit: number
  stats: DocumentStats
  max_upload_bytes: number
}

export interface DocumentChunk {
  id: number
  index: number
  content: string
  token_count: number
  page_start: number | null
  page_end: number | null
  section_title: string | null
  section_path: string[]
  content_checksum: string
}

export interface ChunkList {
  items: DocumentChunk[]
  total: number
  offset: number
  limit: number
}

// Knowledge: embeddings, indexing and search (backend/src/localmind/modules/knowledge/schemas.py)

export type ModelState = 'checking' | 'ready' | 'missing' | 'unavailable' | 'unsupported' | 'downloading'

export interface EmbeddingModel {
  name: string
  state: ModelState
  detail: string | null
  installed: boolean
  size_bytes: number | null
  download_size_bytes: number | null
  download: {
    status: 'idle' | 'downloading' | 'completed' | 'failed'
    completed_bytes: number
    total_bytes: number | null
    progress: number | null
    error_code: string | null
    error_message: string | null
  }
}

export type IndexingStatus =
  | 'not_indexed'
  | 'waiting_for_model'
  | 'queued'
  | 'indexing'
  | 'indexed'
  | 'failed'
  | 'stale'

export interface KnowledgeStatus {
  model: EmbeddingModel
  index: { model_name: string; dimension: number; embeddings: number } | null
  rebuild: { model_name: string; indexed_chunks: number; total_chunks: number } | null
  documents: Partial<Record<IndexingStatus, number>>
  vector_search_available: boolean
}

export interface DocumentIndexing {
  document_id: string
  indexing_status: IndexingStatus
  indexed_chunks: number
  total_chunks: number
  progress: number
  error_code: string | null
  error_message: string | null
}

export type SearchMode = 'hybrid' | 'semantic' | 'keyword'
export type SearchWarning = 'semantic_unavailable' | 'index_incomplete'

export interface SearchRequest {
  query: string
  mode?: SearchMode
  top_k?: number
  document_ids?: string[]
}

export interface RetrievedChunk {
  chunk_id: number
  document_id: string
  document_name: string
  chunk_index: number
  content: string
  page_start: number | null
  page_end: number | null
  section_title: string | null
  section_path: string[]
  semantic_score: number | null
  semantic_rank: number | null
  keyword_rank: number | null
  hybrid_score: number | null
  index_id: number | null
}

export interface SearchResponse {
  query: string
  requested_mode: SearchMode
  effective_mode: SearchMode
  results: RetrievedChunk[]
  total_results: number
  duration_ms: number
  warnings: SearchWarning[]
  timings_ms: Record<string, number>
}
