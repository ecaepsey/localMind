import { useCallback, useEffect, useState } from 'react'
import { ApiError, listDocuments } from '../../api/client'
import type { DocumentList } from '../../api/types'

export const PAGE_SIZE = 25
const POLL_MS = 2000
const SEARCH_DELAY_MS = 250

/** The document list with search and paging; refreshes itself while documents are processing. */
export function useDocumentList() {
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)
  const [data, setData] = useState<DocumentList | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [version, setVersion] = useState(0)
  const refresh = useCallback(() => setVersion((v) => v + 1), [])

  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(query.trim())
      setPage(0)
    }, SEARCH_DELAY_MS)
    return () => clearTimeout(timer)
  }, [query])

  useEffect(() => {
    const controller = new AbortController()
    listDocuments({ q: search, offset: page * PAGE_SIZE, limit: PAGE_SIZE }, controller.signal)
      .then((list) => {
        // Deleting the last document on a page moves back a page.
        if (list.items.length === 0 && page > 0) setPage(page - 1)
        setData(list)
        setError(null)
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setError(err instanceof ApiError ? err : new ApiError('unexpected', '', false))
      })
    return () => controller.abort()
  }, [search, page, version])

  const pending = data ? data.stats.uploaded + data.stats.processing > 0 : false
  useEffect(() => {
    if (!pending) return
    const timer = setInterval(refresh, POLL_MS)
    return () => clearInterval(timer)
  }, [pending, refresh])

  return { query, setQuery, search, page, setPage, data, error, refresh }
}
