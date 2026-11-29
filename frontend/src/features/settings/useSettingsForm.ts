import { useCallback, useEffect, useState } from 'react'
import { ApiError } from '../../api/client'
import type { MessageKey } from '../../i18n/messages'
import type { FieldErrors } from './form'

interface Options<Value, Draft> {
  load: (signal: AbortSignal) => Promise<Value>
  save: (value: Value) => Promise<Value>
  toDraft: (value: Value) => Draft
  fromDraft: (draft: Draft) => Value
  validate: (draft: Draft) => FieldErrors<Draft>
}

type Status = 'loading' | 'ready' | 'saving' | 'load-error'

/** An API error (shown by its code) or, for non-API failures, a fallback message key. */
export interface FormError {
  code: string
  message: string
  fallback: MessageKey
}

function toFormError(err: unknown, fallback: MessageKey): FormError {
  return err instanceof ApiError
    ? { code: err.code, message: err.message, fallback }
    : { code: '', message: '', fallback }
}

/** Load, edit, validate and save one configuration resource. */
export function useSettingsForm<Value, Draft extends object>(options: Options<Value, Draft>) {
  const { load, save, toDraft, fromDraft, validate } = options
  const [status, setStatus] = useState<Status>('loading')
  const [saved, setSaved] = useState<Draft | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [error, setError] = useState<FormError | null>(null)
  const [justSaved, setJustSaved] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setStatus('loading')
    load(controller.signal)
      .then((value) => {
        const initial = toDraft(value)
        setSaved(initial)
        setDraft(initial)
        setError(null)
        setStatus('ready')
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setError(toFormError(err, 'settings.loadFailed'))
        setStatus('load-error')
      })
    return () => controller.abort()
  }, [load, toDraft, attempt])

  const errors: FieldErrors<Draft> = draft ? validate(draft) : {}
  const dirty = draft !== null && saved !== null && JSON.stringify(draft) !== JSON.stringify(saved)

  const setField = useCallback(<K extends keyof Draft>(key: K, value: Draft[K]) => {
    setDraft((current) => (current ? { ...current, [key]: value } : current))
    setJustSaved(false)
  }, [])

  const submit = async () => {
    if (!draft || Object.keys(errors).length > 0) return
    setStatus('saving')
    setError(null)
    try {
      const stored = toDraft(await save(fromDraft(draft)))
      setSaved(stored)
      setDraft(stored)
      setJustSaved(true)
    } catch (err) {
      setError(toFormError(err, 'settings.saveFailed'))
    } finally {
      setStatus('ready')
    }
  }

  const retryLoad = () => setAttempt((n) => n + 1)

  return { status, draft, errors, dirty, error, justSaved, setField, submit, retryLoad }
}
