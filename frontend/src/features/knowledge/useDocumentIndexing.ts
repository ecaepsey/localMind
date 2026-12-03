import { useEffect, useState } from 'react'
import { getDocumentIndexing } from '../../api/client'
import type { DocumentIndexing } from '../../api/types'
import { isIndexingActive } from './format'

const POLL_MS = 2000

/** Search readiness of the given documents, refreshed while any is being prepared. */
export function useDocumentIndexing(ids: string[], refreshKey: unknown): Record<string, DocumentIndexing> {
  const [items, setItems] = useState<Record<string, DocumentIndexing>>({})
  const [tick, setTick] = useState(0)
  const key = ids.join(',')

  useEffect(() => {
    const controller = new AbortController()
    getDocumentIndexing(key ? key.split(',') : [], controller.signal)
      .then((list) => setItems(Object.fromEntries(list.map((item) => [item.document_id, item]))))
      .catch(() => {
        // Readiness is supplementary; the document list shows its own errors.
      })
    return () => controller.abort()
  }, [key, refreshKey, tick])

  const active = Object.values(items).some((item) => isIndexingActive(item.indexing_status))
  useEffect(() => {
    if (!active) return
    const timer = setInterval(() => setTick((v) => v + 1), POLL_MS)
    return () => clearInterval(timer)
  }, [active])

  return items
}
