import { useEffect, useState } from 'react'
import { getHealth } from '../api/client'
import type { HealthResponse } from '../api/types'
import { useI18n } from '../i18n/context'
import type { MessageKey } from '../i18n/messages'

const POLL_INTERVAL_MS = 10_000

type Status = { tone: 'ok' | 'warn' | 'error' | 'pending'; label: MessageKey | null; text?: string; model?: string }

function describe(health: HealthResponse | null, failed: boolean): Status {
  if (failed) return { tone: 'error', label: 'status.unreachable' }
  if (!health) return { tone: 'pending', label: 'status.checking' }
  const { ai_runtime, active_model } = health.components
  if (ai_runtime.status !== 'ok') return { tone: 'error', label: 'status.runtimeOffline' }
  if (active_model.status === 'not_installed') {
    return { tone: 'warn', label: 'status.modelMissing', model: active_model.name }
  }
  return { tone: 'ok', label: null, text: active_model.name }
}

const DOT: Record<Status['tone'], string> = {
  ok: 'bg-emerald-500',
  warn: 'bg-amber-500',
  error: 'bg-red-500',
  pending: 'bg-slate-400',
}

export function StatusBadge() {
  const { t } = useI18n()
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    const poll = async () => {
      try {
        setHealth(await getHealth(controller.signal))
        setFailed(false)
      } catch {
        if (!controller.signal.aborted) setFailed(true)
      }
    }
    void poll()
    const timer = setInterval(poll, POLL_INTERVAL_MS)
    return () => {
      controller.abort()
      clearInterval(timer)
    }
  }, [])

  const status = describe(health, failed)
  return (
    <span
      className="flex items-center gap-2 rounded-full border border-slate-200 px-3 py-1 text-xs text-slate-600 dark:border-slate-700 dark:text-slate-300"
      title={health ? `LocalMind ${health.version}` : undefined}
    >
      <span className={`size-2 rounded-full ${DOT[status.tone]}`} />
      {status.label ? t(status.label, { model: status.model ?? '' }) : status.text}
    </span>
  )
}
