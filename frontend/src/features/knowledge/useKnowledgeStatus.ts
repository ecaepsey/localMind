import { useCallback, useEffect, useState } from 'react'
import { ApiError, getKnowledgeStatus } from '../../api/client'
import type { KnowledgeStatus } from '../../api/types'
import { knowledgeBusy } from './format'

const BUSY_POLL_MS = 2000
const IDLE_POLL_MS = 15000

/** Embedding model and indexing status; refreshes quickly while something is in progress. */
export function useKnowledgeStatus() {
  const [status, setStatus] = useState<KnowledgeStatus | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [version, setVersion] = useState(0)
  const refresh = useCallback(() => setVersion((v) => v + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    getKnowledgeStatus(controller.signal)
      .then((value) => {
        setStatus(value)
        setError(null)
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setError(err instanceof ApiError ? err : new ApiError('unexpected', '', false))
      })
    return () => controller.abort()
  }, [version])

  const busy = status ? knowledgeBusy(status) : false
  useEffect(() => {
    const timer = setInterval(refresh, busy ? BUSY_POLL_MS : IDLE_POLL_MS)
    return () => clearInterval(timer)
  }, [busy, refresh])

  return { status, error, refresh }
}
