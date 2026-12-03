import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, uploadDocument } from '../../api/client'
import type { Translate } from '../../i18n/translate'
import { checkFile, type Problem } from './format'

const PARALLEL_UPLOADS = 2

export type UploadError = { problem: Problem } | { api: ApiError }

export interface UploadItem {
  key: string
  name: string
  size: number
  progress: number
  state: 'queued' | 'uploading' | 'done' | 'error'
  error?: UploadError
}

/** Uploads files one request each, a few at a time, with progress per file. */
export function useUploads(maxBytes: number, t: Translate, onUploaded: () => void) {
  const [items, setItems] = useState<UploadItem[]>([])
  const files = useRef(new Map<string, File>())
  const counter = useRef(0)
  const uploadedRef = useRef(onUploaded)
  useEffect(() => {
    uploadedRef.current = onUploaded
  }, [onUploaded])

  const update = (key: string, change: Partial<UploadItem>) =>
    setItems((current) => current.map((item) => (item.key === key ? { ...item, ...change } : item)))

  const add = useCallback(
    (list: Iterable<File>) => {
      const added: UploadItem[] = []
      for (const file of list) {
        const key = `upload-${++counter.current}`
        const problem = checkFile(file, maxBytes, t)
        if (!problem) files.current.set(key, file)
        added.push({
          key,
          name: file.name,
          size: file.size,
          progress: 0,
          state: problem ? 'error' : 'queued',
          error: problem ? { problem } : undefined,
        })
      }
      setItems((current) => [...added.reverse(), ...current])
    },
    [maxBytes, t],
  )

  useEffect(() => {
    const free = PARALLEL_UPLOADS - items.filter((item) => item.state === 'uploading').length
    // Items are newest first; start the oldest queued ones.
    const next = items
      .filter((item) => item.state === 'queued')
      .reverse()
      .slice(0, Math.max(0, free))
    for (const item of next) {
      const file = files.current.get(item.key)
      if (!file) continue
      files.current.delete(item.key)
      update(item.key, { state: 'uploading' })
      uploadDocument(file, (progress) => update(item.key, { progress }))
        .then(() => {
          update(item.key, { state: 'done', progress: 1 })
          uploadedRef.current()
        })
        .catch((err: unknown) => {
          const api = err instanceof ApiError ? err : new ApiError('unexpected', '', false)
          update(item.key, { state: 'error', error: { api } })
        })
    }
  }, [items])

  const clearFinished = useCallback(() => {
    setItems((current) => current.filter((item) => item.state === 'queued' || item.state === 'uploading'))
  }, [])

  return { items, add, clearFinished }
}
