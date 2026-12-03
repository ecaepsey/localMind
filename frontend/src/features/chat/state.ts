import type {
  CitationInfo,
  KnowledgeMode,
  RetrievalStatus,
  SourceRef,
  StoredMessage,
  ValidationStatus,
} from '../../api/types'

export type MessageStatus = 'complete' | 'streaming' | 'stopped' | 'error' | 'interrupted'

export interface RetrievalInfo {
  status: RetrievalStatus
  found?: number
  used?: number
  warnings: string[]
  code?: string
}

export interface UiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  // Reasoning output from thinking models; shown separately, never part of the answer.
  thinking?: string
  status: MessageStatus
  // `code` is the stable API error code, used to show a translated message.
  error?: { code: string; message: string; retryable: boolean }
  truncated?: boolean
  // User messages: the id that makes resending idempotent.
  clientMessageId?: string
  knowledgeMode?: KnowledgeMode
  retrieval?: RetrievalInfo
  // Sources given to the model, known while the answer streams.
  sources?: SourceRef[]
  // Final sources with excerpts and the cited flag, after the answer is complete.
  citations?: CitationInfo[]
  validation?: ValidationStatus
  unsupported?: boolean
  // Strict mode is generating the answer again because it cited nothing.
  regenerating?: boolean
}

export interface ChatState {
  conversationId: string | null
  messages: UiMessage[]
}

export type ChatAction =
  | { type: 'send'; userId: string; assistantId: string; content: string; clientMessageId: string }
  | { type: 'retry'; assistantId: string }
  | { type: 'start'; id: string; conversationId: string; knowledgeMode: KnowledgeMode }
  | { type: 'retrieval'; id: string; info: RetrievalInfo }
  | { type: 'sources'; id: string; sources: SourceRef[] }
  | { type: 'thinking'; id: string; content: string }
  | { type: 'token'; id: string; content: string }
  | { type: 'regenerate'; id: string }
  | {
      type: 'done'
      id: string
      content: string
      truncated: boolean
      citations: CitationInfo[]
      validation: ValidationStatus
      unsupported: boolean
    }
  | { type: 'stopped'; id: string }
  | { type: 'failed'; id: string; code: string; message: string; retryable: boolean }
  | { type: 'load'; conversationId: string; messages: UiMessage[] }
  | { type: 'reset' }

export const initialChatState: ChatState = { conversationId: null, messages: [] }

function updateMessage(state: ChatState, id: string, patch: Partial<UiMessage>): ChatState {
  return { ...state, messages: state.messages.map((m) => (m.id === id ? { ...m, ...patch } : m)) }
}

function streaming(state: ChatState, id: string): UiMessage | undefined {
  const message = state.messages.find((m) => m.id === id)
  return message?.status === 'streaming' ? message : undefined
}

function placeholder(id: string): UiMessage {
  return { id, role: 'assistant', content: '', status: 'streaming' }
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case 'send':
      return {
        ...state,
        messages: [
          ...state.messages,
          {
            id: action.userId,
            role: 'user',
            content: action.content,
            status: 'complete',
            clientMessageId: action.clientMessageId,
          },
          placeholder(action.assistantId),
        ],
      }
    case 'retry': {
      // Replace the failed or interrupted reply with a new one for the same user message.
      const last = state.messages.at(-1)
      const base = last?.role === 'assistant' ? state.messages.slice(0, -1) : state.messages
      return { ...state, messages: [...base, placeholder(action.assistantId)] }
    }
    case 'start':
      return {
        ...updateMessage(state, action.id, { knowledgeMode: action.knowledgeMode }),
        conversationId: action.conversationId,
      }
    case 'retrieval':
      return streaming(state, action.id) ? updateMessage(state, action.id, { retrieval: action.info }) : state
    case 'sources':
      return streaming(state, action.id) ? updateMessage(state, action.id, { sources: action.sources }) : state
    case 'thinking': {
      const message = streaming(state, action.id)
      if (!message) return state
      return updateMessage(state, action.id, { thinking: (message.thinking ?? '') + action.content })
    }
    case 'token': {
      const message = streaming(state, action.id)
      if (!message) return state
      return updateMessage(state, action.id, { content: message.content + action.content, regenerating: false })
    }
    case 'regenerate':
      return streaming(state, action.id)
        ? updateMessage(state, action.id, { content: '', thinking: undefined, regenerating: true })
        : state
    case 'done':
      return updateMessage(state, action.id, {
        status: 'complete',
        // The server's final text: invalid citations removed, or the standard message.
        content: action.content,
        truncated: action.truncated,
        citations: action.citations,
        validation: action.validation,
        unsupported: action.unsupported,
        regenerating: false,
      })
    case 'stopped':
      return updateMessage(state, action.id, { status: 'stopped', regenerating: false })
    case 'failed':
      return updateMessage(state, action.id, {
        status: 'error',
        regenerating: false,
        error: { code: action.code, message: action.message, retryable: action.retryable },
      })
    case 'load':
      return { conversationId: action.conversationId, messages: action.messages }
    case 'reset':
      return initialChatState
  }
}

export function isStreaming(state: ChatState): boolean {
  return state.messages.some((m) => m.status === 'streaming')
}

/** A stored message as shown in the chat. */
export function fromStored(message: StoredMessage): UiMessage {
  const base: UiMessage = {
    id: message.id,
    role: message.role,
    content: message.content,
    status: 'complete',
    clientMessageId: message.client_message_id ?? undefined,
  }
  if (message.role === 'user') return base
  const status: MessageStatus =
    message.status === 'failed'
      ? 'error'
      : message.status === 'stopped' || message.status === 'interrupted'
        ? message.status
        : 'complete'
  return {
    ...base,
    status,
    error:
      message.status === 'failed'
        ? { code: message.error_code ?? 'generation_failed', message: '', retryable: true }
        : undefined,
    truncated: message.finish_reason === 'length',
    knowledgeMode: message.knowledge_mode ?? undefined,
    retrieval: message.retrieval_status ? { status: message.retrieval_status, warnings: [] } : undefined,
    citations: message.citations,
    validation: message.validation_status ?? undefined,
    unsupported:
      message.knowledge_mode === 'knowledge_only' &&
      (message.validation_status === 'uncited' || message.validation_status === 'no_sources'),
  }
}

/** The user message to resend when retrying the last reply. */
export function lastUserMessage(state: ChatState): UiMessage | undefined {
  return [...state.messages].reverse().find((m) => m.role === 'user')
}
