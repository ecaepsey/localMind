import type { Assistant } from '../../api/types'
import { useI18n } from '../../i18n/context'

/**
 * Choose the assistant for a new conversation. A conversation keeps its assistant, so the
 * choice is locked once the first message was sent. Hidden when there is only one assistant.
 */
export function AssistantPicker({
  assistants,
  current,
  locked,
  onChoose,
}: {
  assistants: Assistant[]
  current: Assistant | null
  locked: boolean
  onChoose: (id: number | null) => void
}) {
  const { t } = useI18n()
  if (assistants.length < 2 || !current) return null
  return (
    <label className="flex items-center gap-2 text-xs">
      <span className="text-slate-500 dark:text-slate-400">{t('chat.assistant')}</span>
      <select
        value={current.id}
        disabled={locked}
        title={locked ? t('chat.assistantLocked') : undefined}
        onChange={(e) => {
          const id = Number(e.target.value)
          onChoose(assistants.find((a) => a.id === id)?.is_default ? null : id)
        }}
        className="max-w-48 rounded-lg border border-slate-300 bg-transparent px-2 py-1 disabled:opacity-70 dark:border-slate-700 dark:bg-slate-900"
      >
        {assistants.map((a) => (
          <option key={a.id} value={a.id}>
            {a.name || t('assistants.unnamed')}
          </option>
        ))}
      </select>
    </label>
  )
}
