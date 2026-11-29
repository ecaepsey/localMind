import { describe, expect, it } from 'vitest'
import { chatReducer, historyForRequest, initialChatState, isStreaming, type ChatState } from './state'

function sent(): ChatState {
  return chatReducer(initialChatState, { type: 'send', userId: 'u1', assistantId: 'a1', content: 'Hi' })
}

describe('chatReducer', () => {
  it('send appends a user message and a streaming placeholder', () => {
    const state = sent()
    expect(state.messages.map((m) => [m.role, m.status])).toEqual([
      ['user', 'complete'],
      ['assistant', 'streaming'],
    ])
    expect(isStreaming(state)).toBe(true)
  })

  it('accumulates tokens and completes', () => {
    let state = sent()
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'Hel' })
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'lo' })
    state = chatReducer(state, { type: 'done', id: 'a1', truncated: false })
    expect(state.messages[1]).toMatchObject({ content: 'Hello', status: 'complete' })
    expect(isStreaming(state)).toBe(false)
  })

  it('accumulates thinking separately from content', () => {
    let state = sent()
    state = chatReducer(state, { type: 'thinking', id: 'a1', content: 'Let me ' })
    state = chatReducer(state, { type: 'thinking', id: 'a1', content: 'think.' })
    state = chatReducer(state, { type: 'token', id: 'a1', content: '51' })
    state = chatReducer(state, { type: 'stopped', id: 'a1' })
    state = chatReducer(state, { type: 'thinking', id: 'a1', content: ' more' })
    expect(state.messages[1]).toMatchObject({ content: '51', thinking: 'Let me think.' })
  })

  it('ignores tokens after stop', () => {
    let state = sent()
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'Hel' })
    state = chatReducer(state, { type: 'stopped', id: 'a1' })
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'lo' })
    expect(state.messages[1]).toMatchObject({ content: 'Hel', status: 'stopped' })
  })

  it('retry replaces the failed reply with a fresh placeholder', () => {
    let state = sent()
    state = chatReducer(state, { type: 'failed', id: 'a1', code: 'ai_runtime_unavailable', message: 'down', retryable: true })
    state = chatReducer(state, { type: 'retry', assistantId: 'a2' })
    expect(state.messages.map((m) => [m.id, m.status])).toEqual([
      ['u1', 'complete'],
      ['a2', 'streaming'],
    ])
  })

  it('reset clears the conversation', () => {
    expect(chatReducer(sent(), { type: 'reset' })).toEqual(initialChatState)
  })
})

describe('historyForRequest', () => {
  it('excludes failed, streaming and empty replies but keeps stopped partial replies', () => {
    let state = sent()
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'partial' })
    state = chatReducer(state, { type: 'stopped', id: 'a1' })
    state = chatReducer(state, { type: 'send', userId: 'u2', assistantId: 'a2', content: 'Again' })
    expect(historyForRequest(state.messages)).toEqual([
      { role: 'user', content: 'Hi' },
      { role: 'assistant', content: 'partial' },
      { role: 'user', content: 'Again' },
    ])
    state = chatReducer(state, { type: 'failed', id: 'a2', code: 'generation_failed', message: 'x', retryable: true })
    expect(historyForRequest(state.messages).at(-1)).toEqual({ role: 'user', content: 'Again' })
  })

  it('never sends thinking back, and drops replies that only have thinking', () => {
    let state = sent()
    state = chatReducer(state, { type: 'thinking', id: 'a1', content: 'reasoning' })
    state = chatReducer(state, { type: 'token', id: 'a1', content: 'answer' })
    state = chatReducer(state, { type: 'done', id: 'a1', truncated: false })
    state = chatReducer(state, { type: 'send', userId: 'u2', assistantId: 'a2', content: 'Next' })
    state = chatReducer(state, { type: 'thinking', id: 'a2', content: 'ran out' })
    state = chatReducer(state, { type: 'done', id: 'a2', truncated: true })
    expect(historyForRequest(state.messages)).toEqual([
      { role: 'user', content: 'Hi' },
      { role: 'assistant', content: 'answer' },
      { role: 'user', content: 'Next' },
    ])
  })
})
