import { useEffect, useState } from 'react'
import { deleteConversation, listConversations } from '../../api/client'
import type { Conversation } from '../../api/types'
import { useI18n } from '../../i18n/context'

interface Props {
  activeId: string | null
  // Changes whenever the list should be loaded again (a new or updated conversation).
  refreshKey: unknown
  onSelect: (id: string) => void
  onDeleted: (id: string) => void
}

export function ConversationList({ activeId, refreshKey, onSelect, onDeleted }: Props) {
  const { t } = useI18n()
  const [items, setItems] = useState<Conversation[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [version, setVersion] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    listConversations(controller.signal)
      .then((list) => {
        setItems(list)
        setFailed(false)
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true)
      })
    return () => controller.abort()
  }, [refreshKey, version])

  const remove = async (id: string) => {
    if (!window.confirm(t('conv.deleteConfirm'))) return
    try {
      await deleteConversation(id)
      onDeleted(id)
    } finally {
      setVersion((v) => v + 1)
    }
  }

  return (
    <nav aria-label={t('conv.title')} className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto p-2 text-sm">
      <p className="px-2 py-1 text-xs font-medium text-slate-500 dark:text-slate-400">{t('conv.title')}</p>
      {failed && <p className="px-2 text-red-600 dark:text-red-400">{t('conv.loadFailed')}</p>}
      {items?.length === 0 && <p className="px-2 text-slate-500">{t('conv.empty')}</p>}
      {items?.map((c) => (
        <div
          key={c.id}
          className={
            'group flex items-center gap-1 rounded-lg ' +
            (c.id === activeId ? 'bg-slate-200 dark:bg-slate-800' : 'hover:bg-slate-100 dark:hover:bg-slate-800/60')
          }
        >
          <button
            onClick={() => onSelect(c.id)}
            aria-current={c.id === activeId ? 'page' : undefined}
            className="min-w-0 flex-1 truncate px-2 py-1.5 text-left"
            title={c.title}
          >
            {c.title}
          </button>
          <button
            onClick={() => void remove(c.id)}
            aria-label={`${t('conv.delete')}: ${c.title}`}
            className="px-2 py-1 text-xs text-slate-400 opacity-0 group-hover:opacity-100 hover:text-red-600 focus:opacity-100"
          >
            ✕
          </button>
        </div>
      ))}
    </nav>
  )
}
