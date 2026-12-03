import { useEffect, useState } from 'react'
import { getKnowledgeSettings, getKnowledgeStatus } from '../../api/client'
import type { KnowledgeSettings, KnowledgeStatus } from '../../api/types'
import { useI18n } from '../../i18n/context'
import type { MessageKey } from '../../i18n/messages'

const REFRESH_MS = 30_000

/** The assistant's knowledge mode and whether the knowledge base can be used, in plain words. */
export function KnowledgeBadge({ refreshKey }: { refreshKey: unknown }) {
  const { t } = useI18n()
  const [settings, setSettings] = useState<KnowledgeSettings | null>(null)
  const [status, setStatus] = useState<KnowledgeStatus | null>(null)
  const [tick, setTick] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    Promise.all([getKnowledgeSettings(controller.signal), getKnowledgeStatus(controller.signal)])
      .then(([s, k]) => {
        setSettings(s)
        setStatus(k)
      })
      .catch(() => {
        // The badge is informational; the chat shows its own errors.
      })
    return () => controller.abort()
  }, [refreshKey, tick])

  useEffect(() => {
    const timer = setInterval(() => setTick((v) => v + 1), REFRESH_MS)
    return () => clearInterval(timer)
  }, [])

  if (!settings) return null
  let detail: { key: MessageKey; params?: Record<string, number>; tone: string } | null = null
  if (settings.mode !== 'general' && status) {
    const docs = status.documents
    const indexed = docs.indexed ?? 0
    const preparing = (docs.queued ?? 0) + (docs.indexing ?? 0) + (docs.waiting_for_model ?? 0)
    if (status.model.state !== 'ready' && status.model.state !== 'downloading' && indexed === 0) {
      detail = { key: 'kbadge.keywordOnly', tone: 'text-amber-600 dark:text-amber-400' }
    } else if (indexed > 0) {
      detail = { key: 'kbadge.ready', params: { count: indexed }, tone: 'text-emerald-700 dark:text-emerald-400' }
    } else if (preparing > 0) {
      detail = { key: 'kbadge.preparing', tone: 'text-sky-700 dark:text-sky-300' }
    } else {
      detail = { key: 'kbadge.empty', tone: 'text-amber-600 dark:text-amber-400' }
    }
  }
  return (
    <span className="hidden items-center gap-2 rounded-full border border-slate-200 px-2.5 py-1 text-xs sm:inline-flex dark:border-slate-700">
      <span className="font-medium">{t(`kmode.${settings.mode}`)}</span>
      {detail && <span className={detail.tone}>{t(detail.key, detail.params)}</span>}
    </span>
  )
}
