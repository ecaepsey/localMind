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

// POST /chat/stream: one message; the server keeps the conversation. Resending the same
// client_message_id retries an unanswered message instead of storing it twice.
export interface ChatTurnRequest {
  conversation_id?: string
  client_message_id: string
  message: string
  model?: string
  // Only for a new conversation; omitted means the default assistant.
  assistant_id?: number
}

export type KnowledgeMode = 'general' | 'assisted' | 'knowledge_only'
export type RetrievalStatus = 'skipped' | 'started' | 'completed' | 'fallback' | 'empty' | 'unavailable' | 'failed'
export type ValidationStatus =
  | 'general'
  | 'supported'
  | 'uncited'
  | 'insufficient'
  | 'no_sources'
  | 'replaced'
  | 'empty'
export type SourceAvailability = 'available' | 'changed' | 'deleted'

/** A source given to the model, as announced while the answer streams. */
export interface SourceRef {
  source_id: string
  number: number
  document_id: string | null
  document_name: string
  page_start: number | null
  page_end: number | null
  section_title: string | null
  section_path: string[]
}

/** A stored source of an answer, with its excerpt and whether the answer cited it. */
export interface CitationInfo extends SourceRef {
  cited: boolean
  availability: SourceAvailability
  chunk_id: number | null
  excerpt: string | null
}

export type ChatStreamEvent =
  | {
      type: 'start'
      conversation_id: string
      user_message_id: string
      message_id: string
      model: string
      knowledge_mode: KnowledgeMode
      assistant_id?: number | null
    }
  | {
      type: 'retrieval'
      status: RetrievalStatus
      effective_mode?: string
      found?: number
      used?: number
      warnings?: string[]
      code?: string
    }
  | { type: 'sources'; sources: SourceRef[] }
  | { type: 'thinking'; content: string }
  | { type: 'token'; content: string }
  | { type: 'retry'; reason: string }
  | {
      type: 'done'
      message_id: string
      content: string
      finish_reason: 'stop' | 'length'
      retrieval_status: RetrievalStatus
      validation_status: ValidationStatus
      unsupported: boolean
      citations: CitationInfo[]
    }
  | { type: 'error'; code: string; message: string; retryable: boolean }

export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
  // null: the default assistant.
  assistant_id: number | null
}

export interface StoredMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  status: 'streaming' | 'complete' | 'stopped' | 'failed' | 'interrupted'
  created_at: string
  client_message_id: string | null
  knowledge_mode: KnowledgeMode | null
  retrieval_status: RetrievalStatus | null
  validation_status: ValidationStatus | null
  finish_reason: string | null
  error_code: string | null
  citations: CitationInfo[]
}

export interface ConversationDetail {
  conversation: Conversation
  messages: StoredMessage[]
}

// GET and PUT /assistant/knowledge. PUT is a full replacement.
export interface KnowledgeSettings {
  mode: KnowledgeMode
  top_k: number
  retrieval_mode: 'hybrid' | 'semantic' | 'keyword'
  min_similarity: number | null
  knowledge_budget_tokens: number | null
  strict_citations: boolean
}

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
  // Disabled documents are kept but never used in answers or search.
  enabled: boolean
  collection_ids: string[]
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
  disabled: number
  total_bytes: number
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
  collection_ids?: string[]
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

// Phase 6 administration (backend modules collections, assistant, documents, jobs, admin, backup)

export interface Collection {
  id: string
  name: string
  description: string
  document_count: number
  // Processed and enabled documents.
  ready_count: number
  // Assistants limited to this collection.
  assistant_count: number
  created_at: string
  updated_at: string
}

export interface CollectionInput {
  name: string
  description: string
}

// PATCH /documents/{id}: omitted fields stay unchanged.
export interface DocumentUpdate {
  filename?: string
  enabled?: boolean
  collection_ids?: string[]
}

export interface DocumentFilter {
  q?: string
  status?: DocumentStatus
  enabled?: boolean
  // A collection id, or "none" for documents in no collection.
  collection?: string
}

export type BulkAction =
  | 'retry'
  | 'reprocess'
  | 'cancel'
  | 'delete'
  | 'enable'
  | 'disable'
  | 'add_to_collection'
  | 'remove_from_collection'

export interface BulkRequest {
  action: BulkAction
  document_ids?: string[]
  filter?: DocumentFilter
  collection_id?: string
}

export interface BulkResult {
  succeeded: number
  failed: { document_id: string; code: string; message: string }[]
}

export interface Assistant extends AssistantConfig {
  id: number
  knowledge: KnowledgeSettings
  // null: every enabled document; a list: only these collections.
  collection_ids: string[] | null
  is_default: boolean
  created_at: string | null
  updated_at: string | null
}

export interface AssistantInput extends AssistantConfig {
  knowledge: KnowledgeSettings
  collection_ids: string[] | null
}

export type JobStage = 'extraction' | 'indexing'
export type JobStatus = 'queued' | 'running' | 'failed' | 'cancelled' | 'waiting_for_model'

export interface Job {
  document_id: string
  filename: string
  stage: JobStage
  status: JobStatus
  progress: number | null
  error_code: string | null
  error_message: string | null
  updated_at: string | null
}

export type JobCounts = Record<JobStatus, number>

export interface JobsOverview {
  paused: boolean
  extraction: JobCounts
  indexing: JobCounts
  indexed_documents: number
  processed_documents: number
  jobs: Job[]
}

export type Health = 'good' | 'attention' | 'problem'

export interface HealthIssue {
  code: string
  severity: 'problem' | 'attention' | 'info'
  count: number | null
}

export interface InstalledModel {
  id: string
  size_bytes: number | null
  family: string | null
  parameter_size: string | null
  quantization: string | null
}

export interface RuntimeInfo {
  available: boolean
  version: string | null
  detail: string | null
  chat_model: string
  chat_model_status: 'ok' | 'not_installed' | 'unknown'
  installed_models: InstalledModel[]
}

export interface AdminOverview {
  health: Health
  issues: HealthIssue[]
  documents: DocumentStats
  collections: number
  assistants: number
  jobs: Omit<JobsOverview, 'jobs'>
  knowledge: KnowledgeStatus
  runtime: RuntimeInfo
  storage_bytes: number
  disk_free_bytes: number | null
}

export interface Diagnostics {
  version: string
  python_version: string
  data_dir: string
  documents_dir: string
  health: Health
  issues: HealthIssue[]
  runtime: RuntimeInfo
  knowledge: KnowledgeStatus
  resources: {
    cpu_percent: number | null
    cpu_count: number | null
    memory_total_bytes: number | null
    memory_available_bytes: number | null
    disk_total_bytes: number | null
    disk_free_bytes: number | null
    platform: string
  }
  database: {
    schema_version: number
    database_bytes: number
    // Free space inside the database file that compacting returns to the disk.
    reclaimable_bytes: number
    vector_search_available: boolean
    active_index_embeddings: number | null
    vector_rows: number | null
    keyword_missing: number
    keyword_extra: number
    documents_without_file: string[]
    leftover_folders: number
    // PRAGMA quick_check result; null until a check is run. ["ok"] when healthy.
    integrity: string[] | null
    consistent: boolean
  }
  documents_bytes: number
  backups_bytes: number
}

export type RepairAction =
  | 'rebuild_keyword_index'
  | 'rebuild_vector_index'
  | 'remove_leftover_files'
  | 'compact_database'

export interface BackupInfo {
  name: string
  size_bytes: number
  created_at: string | null
  app_version: string | null
  schema_version: number | null
  includes_conversations: boolean | null
  documents: number | null
  // Set when the file cannot be restored.
  error_code: string | null
  error_message: string | null
}

export interface BackupOperation {
  kind: 'backup' | 'restore' | null
  state: 'idle' | 'running' | 'succeeded' | 'failed'
  stage: string | null
  progress: number | null
  backup_name: string | null
  error_code: string | null
  error_message: string | null
  started_at: string | null
  finished_at: string | null
}

export interface BackupList {
  items: BackupInfo[]
  operation: BackupOperation
  estimated_backup_bytes: number
  disk_free_bytes: number | null
  max_upload_bytes: number
}

export interface BackupVerification {
  name: string
  valid: true
  app_version: string
  schema_version: number
  created_at: string
  includes_conversations: boolean
  documents: number
  files: number
  total_bytes: number
  missing_files: number
}

// Phase 7 setup wizard and desktop app (backend modules/setup)

export type SetupStep = 'welcome' | 'hardware' | 'model' | 'download' | 'business' | 'assistant' | 'documents' | 'ready'

export interface SetupState {
  completed: boolean
  step: SetupStep
}

export interface ModelOption {
  name: string
  size_bytes: number
  min_memory_bytes: number
  experimental: boolean
  installed: boolean
}

export type RuntimeState =
  | 'unmanaged'
  | 'external'
  | 'not_installed'
  | 'unsupported'
  | 'downloading'
  | 'installing'
  | 'starting'
  | 'running'
  | 'stopped'
  | 'failed'

export interface DownloadInfo {
  status: 'idle' | 'downloading' | 'completed' | 'failed'
  completed_bytes: number
  total_bytes: number | null
  progress: number | null
  error_code: string | null
  error_message: string | null
}

export interface SetupStatus extends SetupState {
  hardware: {
    os: string
    os_version: string
    architecture: string
    cpu: string
    cpu_cores: number | null
    memory_total_bytes: number | null
    memory_available_bytes: number | null
    disk_free_bytes: number | null
    gpus: { name: string; memory_bytes: number | null; vendor: string }[]
  }
  recommendation: {
    chat_model: string
    options: ModelOption[]
    // memory_insufficient, memory_low, disk_low, architecture_unsupported, cpu_only
    warnings: string[]
    download_bytes: number
  }
  runtime: {
    state: RuntimeState
    private: boolean
    version: string | null
    reachable: boolean
    download_bytes: number
    download_total: number | null
    error_code: string | null
    error_message: string | null
  }
  chat_model: { name: string; installed: boolean; download: DownloadInfo }
  embedding_model: { name: string; installed: boolean; download: DownloadInfo }
  preparing: boolean
  ready: boolean
  error_code: string | null
  error_message: string | null
}

export interface DesktopInfo {
  version: string
  // The installed app: LocalMind manages the AI runtime and can quit.
  managed: boolean
  autostart_supported: boolean
  autostart_enabled: boolean
}

export interface UpdateStatus {
  current_version: string
  // False when no update source or signing key is configured.
  enabled: boolean
  // Installing needs the installed Windows app.
  can_install: boolean
  checked_at: string | null
  release: { version: string; released_at: string | null; size: number; notes: Record<string, string> } | null
  available: boolean
  error_code: string | null
  error_message: string | null
  download: 'idle' | 'downloading' | 'ready' | 'failed'
  downloaded_bytes: number
  last_result: { result: string; from_version: string; to_version: string } | null
}
