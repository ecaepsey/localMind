import { useCallback, useEffect, useState } from 'react'

/**
 * Load data with loading and error states; `refresh` reloads it, and `pollMs` keeps it fresh
 * while the page is open (errors keep the last data visible).
 */
export function useLoad<T>(load: (signal: AbortSignal) => Promise<T>, pollMs?: number) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [version, setVersion] = useState(0)
  const refresh = useCallback(() => setVersion((v) => v + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal)
      .then((value) => {
        setData(value)
        setError(null)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(err)
      })
    return () => controller.abort()
  }, [load, version])

  useEffect(() => {
    if (!pollMs) return
    const timer = setInterval(refresh, pollMs)
    return () => clearInterval(timer)
  }, [pollMs, refresh])

  return { data, error, refresh, setData }
}

/** Run an action with a busy flag and an error; returns whether it succeeded. */
export function useAction() {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const run = useCallback(async (key: string, action: () => Promise<unknown>): Promise<boolean> => {
    setBusy(key)
    setError(null)
    try {
      await action()
      return true
    } catch (err) {
      setError(err)
      return false
    } finally {
      setBusy(null)
    }
  }, [])
  return { busy, error, run, clearError: () => setError(null) }
}
