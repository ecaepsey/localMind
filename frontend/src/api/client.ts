import { createSseParser } from '../lib/sse'
import type {
  ApiErrorBody,
  AssistantConfig,
  BusinessProfile,
  ChatStreamEvent,
  ChatStreamRequest,
  HealthResponse,
} from './types'

const API_BASE = '/api/v1'

export class ApiError extends Error {
  readonly code: string
  readonly retryable: boolean

  constructor(code: string, message: string, retryable: boolean) {
    super(message)
    this.code = code
    this.retryable = retryable
  }
}

async function toApiError(response: Response): Promise<ApiError> {
  try {
    const body = (await response.json()) as Partial<ApiErrorBody>
    if (body.error) return new ApiError(body.error.code, body.error.message, body.error.retryable)
  } catch {
    // Not a JSON error envelope (e.g. validation error or proxy failure).
  }
  if (response.status === 422) {
    return new ApiError('invalid_request', 'The request was rejected as invalid.', false)
  }
  return new ApiError(
    'http_error',
    `The server responded with an error (${response.status}).`,
    response.status >= 500,
  )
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

/**
 * POST a chat request and invoke `onEvent` for each SSE event as it arrives.
 * Resolves when the stream ends; rejects with ApiError on HTTP-level failures and with an
 * AbortError DOMException if `signal` is aborted.
 */
export async function streamChat(
  request: ChatStreamRequest,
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
