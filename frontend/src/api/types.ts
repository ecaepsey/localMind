// Mirrors the backend contracts in backend/src/localmind/modules/*/

export interface ApiErrorBody {
  error: { code: string; message: string; retryable: boolean }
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
