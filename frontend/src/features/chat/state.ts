import type { ChatMessageIn } from '../../api/types'

export type MessageStatus = 'complete' | 'streaming' | 'stopped' | 'error'

export interface UiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  // Reasoning output from thinking models; shown separately and never sent back as history.
  thinking?: string
  status: MessageStatus
  // `code` is the stable API error code, used to show a translated message.
  error?: { code: string; message: string; retryable: boolean }
  truncated?: boolean
}

export interface ChatState {
  messages: UiMessage[]
}

export type ChatAction =
  | { type: 'send'; userId: string; assistantId: string; content: string }
  | { type: 'retry'; assistantId: string }
  | { type: 'thinking'; id: string; content: string }
  | { type: 'token'; id: string; content: string }
  | { type: 'done'; id: string; truncated: boolean }
  | { type: 'stopped'; id: string }
  | { type: 'failed'; id: string; code: string; message: string; retryable: boolean }
  | { type: 'reset' }

export const initialChatState: ChatState = { messages: [] }

function updateMessage(state: ChatState, id: string, patch: Partial<UiMessage>): ChatState {
  return {
    messages: state.messages.map((m) => (m.id === id ? { ...m, ...patch } : m)),
  }
}

function placeholder(id: string): UiMessage {
  return { id, role: 'assistant', content: '', status: 'streaming' }
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case 'send':
      return {
        messages: [
          ...state.messages,
          { id: action.userId, role: 'user', content: action.content, status: 'complete' },
          placeholder(action.assistantId),
        ],
      }
    case 'retry': {
      // Drop the failed assistant reply and generate a new one for the same user message.
      const last = state.messages.at(-1)
      const base = last?.role === 'assistant' ? state.messages.slice(0, -1) : state.messages
      return { messages: [...base, placeholder(action.assistantId)] }
    }
    case 'thinking': {
      const message = state.messages.find((m) => m.id === action.id)
      if (!message || message.status !== 'streaming') return state
      return updateMessage(state, action.id, { thinking: (message.thinking ?? '') + action.content })
    }
    case 'token': {
      const message = state.messages.find((m) => m.id === action.id)
      if (!message || message.status !== 'streaming') return state
      return updateMessage(state, action.id, { content: message.content + action.content })
    }
    case 'done':
      return updateMessage(state, action.id, { status: 'complete', truncated: action.truncated })
    case 'stopped':
      return updateMessage(state, action.id, { status: 'stopped' })
    case 'failed':
      return updateMessage(state, action.id, {
        status: 'error',
        error: { code: action.code, message: action.message, retryable: action.retryable },
      })
    case 'reset':
      return initialChatState
  }
}

export function isStreaming(state: ChatState): boolean {
  return state.messages.some((m) => m.status === 'streaming')
}

/** Conversation history to send to the backend: everything except failed or empty replies. */
export function historyForRequest(messages: UiMessage[]): ChatMessageIn[] {
  return messages
    .filter((m) => m.status !== 'error' && m.status !== 'streaming' && m.content.trim() !== '')
    .map((m) => ({ role: m.role, content: m.content }))
}
