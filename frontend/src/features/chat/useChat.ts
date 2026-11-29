import { useCallback, useEffect, useReducer, useRef } from 'react'
import { ApiError, streamChat } from '../../api/client'
import { newId } from '../../lib/id'
import type { ChatStreamEvent } from '../../api/types'
import { chatReducer, historyForRequest, initialChatState, isStreaming, type UiMessage } from './state'

export function useChat() {
  const [state, dispatch] = useReducer(chatReducer, initialChatState)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => () => abortRef.current?.abort(), [])

  const run = useCallback(async (messages: UiMessage[], assistantId: string) => {
    const controller = new AbortController()
    abortRef.current = controller
    let finished = false
    const onEvent = (event: ChatStreamEvent) => {
      switch (event.type) {
        case 'thinking':
          dispatch({ type: 'thinking', id: assistantId, content: event.content })
          break
        case 'token':
          dispatch({ type: 'token', id: assistantId, content: event.content })
          break
        case 'done':
          finished = true
          dispatch({ type: 'done', id: assistantId, truncated: event.finish_reason === 'length' })
          break
        case 'error':
          finished = true
          dispatch({
            type: 'failed',
            id: assistantId,
            code: event.code,
            message: event.message,
            retryable: event.retryable,
          })
          break
      }
    }
    try {
      await streamChat({ messages: historyForRequest(messages) }, onEvent, controller.signal)
      if (!finished) {
        dispatch({
          type: 'failed',
          id: assistantId,
          code: 'stream_incomplete',
          message: 'The response ended unexpectedly.',
          retryable: true,
        })
      }
    } catch (err) {
      if (controller.signal.aborted) {
        dispatch({ type: 'stopped', id: assistantId })
      } else if (err instanceof ApiError) {
        dispatch({ type: 'failed', id: assistantId, code: err.code, message: err.message, retryable: err.retryable })
      } else {
        dispatch({ type: 'failed', id: assistantId, code: 'unexpected', message: 'Unexpected error.', retryable: true })
      }
    } finally {
      if (abortRef.current === controller) abortRef.current = null
    }
  }, [])

  const send = useCallback(
    (content: string) => {
      const text = content.trim()
      if (!text || isStreaming(state)) return
      const userId = newId()
      const assistantId = newId()
      dispatch({ type: 'send', userId, assistantId, content: text })
      void run([...state.messages, { id: userId, role: 'user', content: text, status: 'complete' }], assistantId)
    },
    [state, run],
  )

  const retry = useCallback(() => {
    if (isStreaming(state)) return
    const assistantId = newId()
    const last = state.messages.at(-1)
    const base = last?.role === 'assistant' ? state.messages.slice(0, -1) : state.messages
    dispatch({ type: 'retry', assistantId })
    void run(base, assistantId)
  }, [state, run])

  const stop = useCallback(() => abortRef.current?.abort(), [])

  const reset = useCallback(() => {
    abortRef.current?.abort()
    dispatch({ type: 'reset' })
  }, [])

  return { messages: state.messages, streaming: isStreaming(state), send, retry, stop, reset }
}
