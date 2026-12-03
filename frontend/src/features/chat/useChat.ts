import { useCallback, useEffect, useReducer, useRef } from 'react'
import { ApiError, getConversation, streamChat } from '../../api/client'
import type { ChatStreamEvent } from '../../api/types'
import { newId } from '../../lib/id'
import { chatReducer, fromStored, initialChatState, isStreaming, lastUserMessage } from './state'

interface Options {
  // The conversation in the URL; null for a new conversation; undefined while another page is
  // shown (the current conversation, and a reply being generated, are kept).
  conversationId: string | null | undefined
  // Called when the server created a conversation for the first message.
  onConversationCreated: (id: string) => void
}

export function useChat({ conversationId, onConversationCreated }: Options) {
  const [state, dispatch] = useReducer(chatReducer, initialChatState)
  const abortRef = useRef<AbortController | null>(null)
  const createdRef = useRef(onConversationCreated)
  useEffect(() => {
    createdRef.current = onConversationCreated
  }, [onConversationCreated])

  useEffect(() => () => abortRef.current?.abort(), [])

  // Load a stored conversation when the URL points to one we do not show yet. If it cannot
  // be loaded (deleted, server down), the chat starts empty.
  useEffect(() => {
    if (conversationId === undefined || conversationId === state.conversationId) return
    if (conversationId === null) {
      abortRef.current?.abort()
      dispatch({ type: 'reset' })
      return
    }
    const controller = new AbortController()
    getConversation(conversationId, controller.signal)
      .then((detail) => {
        dispatch({ type: 'load', conversationId, messages: detail.messages.map(fromStored) })
      })
      .catch(() => {
        if (!controller.signal.aborted) dispatch({ type: 'reset' })
      })
    return () => controller.abort()
  }, [conversationId, state.conversationId])

  const run = useCallback(
    async (message: string, clientMessageId: string, assistantId: string, existingConversation: string | null) => {
      const controller = new AbortController()
      abortRef.current = controller
      let finished = false
      const onEvent = (event: ChatStreamEvent) => {
        switch (event.type) {
          case 'start':
            dispatch({
              type: 'start',
              id: assistantId,
              conversationId: event.conversation_id,
              knowledgeMode: event.knowledge_mode,
            })
            if (existingConversation === null) createdRef.current(event.conversation_id)
            break
          case 'retrieval':
            dispatch({
              type: 'retrieval',
              id: assistantId,
              info: {
                status: event.status,
                found: event.found,
                used: event.used,
                warnings: event.warnings ?? [],
                code: event.code,
              },
            })
            break
          case 'sources':
            dispatch({ type: 'sources', id: assistantId, sources: event.sources })
            break
          case 'thinking':
            dispatch({ type: 'thinking', id: assistantId, content: event.content })
            break
          case 'token':
            dispatch({ type: 'token', id: assistantId, content: event.content })
            break
          case 'retry':
            dispatch({ type: 'regenerate', id: assistantId })
            break
          case 'done':
            finished = true
            dispatch({
              type: 'done',
              id: assistantId,
              content: event.content,
              truncated: event.finish_reason === 'length',
              citations: event.citations,
              validation: event.validation_status,
              unsupported: event.unsupported,
            })
            break
          case 'error':
            finished = true
            dispatch({ type: 'failed', id: assistantId, code: event.code, message: event.message, retryable: event.retryable })
            break
        }
      }
      try {
        await streamChat(
          {
            message,
            client_message_id: clientMessageId,
            ...(existingConversation ? { conversation_id: existingConversation } : {}),
          },
          onEvent,
          controller.signal,
        )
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
    },
    [],
  )

  const send = useCallback(
    (content: string) => {
      const text = content.trim()
      if (!text || isStreaming(state)) return
      const clientMessageId = newId()
      const assistantId = newId()
      dispatch({ type: 'send', userId: newId(), assistantId, content: text, clientMessageId })
      void run(text, clientMessageId, assistantId, state.conversationId)
    },
    [state, run],
  )

  // Resend the last user message with the same id: the server answers it again without
  // storing it twice.
  const retry = useCallback(() => {
    const user = lastUserMessage(state)
    if (isStreaming(state) || !user?.clientMessageId) return
    const assistantId = newId()
    dispatch({ type: 'retry', assistantId })
    void run(user.content, user.clientMessageId, assistantId, state.conversationId)
  }, [state, run])

  const stop = useCallback(() => abortRef.current?.abort(), [])

  return {
    conversationId: state.conversationId,
    messages: state.messages,
    streaming: isStreaming(state),
    send,
    retry,
    stop,
  }
}
