import { describe, expect, it } from 'vitest'
import type { CitationInfo, StoredMessage } from '../../api/types'
import { chatReducer, fromStored, initialChatState, isStreaming, lastUserMessage, type ChatState } from './state'

function sent(): ChatState {
  return chatReducer(initialChatState, {
    type: 'send',
    userId: 'u1',
    assistantId: 'a1',
    content: 'Hi',
    clientMessageId: 'c1',
  })
}

function done(state: ChatState, id: string, content: string, extra: Partial<{ unsupported: boolean }> = {}): ChatState {
  return chatReducer(state, {
    type: 'done',
    id,
    content,
    truncated: false,
    citations: [],
    validation: 'supported',
    unsupported: extra.unsupported ?? false,
  })
}

const CITATION: CitationInfo = {
  source_id: 'S1',
  number: 1,
  cited: true,
  availability: 'available',
  document_id: 'd',
  chunk_id: 3,
  document_name: 'guide.pdf',
  page_start: 12,
  page_end: 12,
  section_title: 'Troubleshooting',
  section_path: ['Troubleshooting'],
  excerpt: 'Error 502…',
}

describe('chatReducer', () => {
  it('send appends a user message with its client id and a streaming placeholder', () => {
    const state = sent()
    expect(state.messages.map((m) => [m.role, m.status])).toEqual([
      ['user', 'complete'],
      ['assistant', 'streaming'],
    ])
    expect(state.messages[0].clientMessageId).toBe('c1')
    expect(isStreaming(state)).toBe(true)
  })

  it('records the conversation, retrieval and sources, then takes the final server text', () => {
    let state = sent()
    state = chatReducer(state, { type: 'start', id: 'a1', conversationId: 'conv', knowledgeMode: 'knowledge_only' })
    state = chatReducer(state, { type: 'retrieval', id: 'a1', info: { status: 'started', warnings: [] } })
    state = chatReducer(state, { type: 'retrieval', id: 'a1', info: { status: 'completed', used: 1, warnings: [] } })
    state = chatReducer(state, { type: 'sources', id: 'a1', sources: [CITATION] })
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'Host down [S1]. See [S9].' })
    state = chatReducer(state, {
      type: 'done',
      id: 'a1',
      content: 'Host down [S1]. See.',
      truncated: false,
      citations: [CITATION],
      validation: 'supported',
      unsupported: false,
    })
    expect(state.conversationId).toBe('conv')
    expect(state.messages[1]).toMatchObject({
      status: 'complete',
      content: 'Host down [S1]. See.',
      knowledgeMode: 'knowledge_only',
      retrieval: { status: 'completed', used: 1 },
      citations: [CITATION],
      validation: 'supported',
    })
  })

  it('clears provisional text when strict mode asks again', () => {
    let state = sent()
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'uncited' })
    state = chatReducer(state, { type: 'regenerate', id: 'a1' })
    expect(state.messages[1]).toMatchObject({ content: '', regenerating: true })
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'cited [S1]' })
    expect(state.messages[1]).toMatchObject({ content: 'cited [S1]', regenerating: false })
  })

  it('accumulates thinking separately and ignores tokens after stop', () => {
    let state = sent()
    state = chatReducer(state, { type: 'thinking', id: 'a1', content: 'Let me ' })
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'Hel' })
    state = chatReducer(state, { type: 'stopped', id: 'a1' })
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'lo' })
    state = chatReducer(state, { type: 'thinking', id: 'a1', content: 'more' })
    expect(state.messages[1]).toMatchObject({ content: 'Hel', thinking: 'Let me ', status: 'stopped' })
  })

  it('retry replaces the failed reply and keeps the user message for resending', () => {
    let state = sent()
    state = chatReducer(state, { type: 'failed', id: 'a1', code: 'ai_runtime_unavailable', message: 'down', retryable: true })
    state = chatReducer(state, { type: 'retry', assistantId: 'a2' })
    expect(state.messages.map((m) => [m.id, m.status])).toEqual([
      ['u1', 'complete'],
      ['a2', 'streaming'],
    ])
    expect(lastUserMessage(state)?.clientMessageId).toBe('c1')
  })

  it('load replaces the conversation and reset starts a new one', () => {
    const loaded = chatReducer(done(sent(), 'a1', 'x'), { type: 'load', conversationId: 'c', messages: [] })
    expect(loaded).toEqual({ conversationId: 'c', messages: [] })
    expect(chatReducer(sent(), { type: 'reset' })).toEqual(initialChatState)
  })
})

function stored(patch: Partial<StoredMessage>): StoredMessage {
  return {
    id: 'm1',
    role: 'assistant',
    content: 'Answer',
    status: 'complete',
    created_at: '2026-12-03T00:00:00Z',
    client_message_id: null,
    knowledge_mode: 'knowledge_only',
    retrieval_status: 'completed',
    validation_status: 'supported',
    finish_reason: 'stop',
    error_code: null,
    citations: [CITATION],
    ...patch,
  }
}

describe('fromStored', () => {
  it('restores answers with their sources and flags', () => {
    expect(fromStored(stored({}))).toMatchObject({
      status: 'complete',
      citations: [CITATION],
      validation: 'supported',
      unsupported: false,
      retrieval: { status: 'completed' },
    })
    expect(fromStored(stored({ validation_status: 'uncited' })).unsupported).toBe(true)
    expect(fromStored(stored({ knowledge_mode: 'assisted', validation_status: 'uncited' })).unsupported).toBe(false)
  })

  it('maps failed, interrupted and truncated replies', () => {
    expect(fromStored(stored({ status: 'failed', error_code: 'ai_runtime_unavailable' }))).toMatchObject({
      status: 'error',
      error: { code: 'ai_runtime_unavailable', retryable: true },
    })
    expect(fromStored(stored({ status: 'interrupted' })).status).toBe('interrupted')
    expect(fromStored(stored({ finish_reason: 'length' })).truncated).toBe(true)
  })

  it('keeps the client id of user messages', () => {
    expect(fromStored(stored({ role: 'user', client_message_id: 'c9' }))).toMatchObject({
      role: 'user',
      clientMessageId: 'c9',
      status: 'complete',
    })
  })
})
