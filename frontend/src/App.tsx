import { useCallback, useRef } from 'react'
import { StatusBadge } from './components/StatusBadge'
import { ChatView } from './features/chat/ChatView'
import { DocumentPage } from './features/documents/DocumentPage'
import { KNOWLEDGE_PATH, KnowledgeBasePage } from './features/documents/KnowledgeBasePage'
import { SEARCH_PATH } from './features/knowledge/format'
import { SearchPage } from './features/knowledge/SearchPage'
import { useChat } from './features/chat/useChat'
import { SettingsPage } from './features/settings/SettingsPage'
import { useI18n } from './i18n/context'
import { LOCALES, isLocale } from './i18n/translate'
import { navigate, usePathname } from './lib/navigation'

const SETTINGS_PATH = '/settings'

export default function App() {
  const { t, locale, setLocale } = useI18n()
  const chat = useChat()
  const path = usePathname()
  const onSettings = path === SETTINGS_PATH
  const onKnowledge = path === KNOWLEDGE_PATH || path.startsWith(`${KNOWLEDGE_PATH}/`)
  const onSearch = path === SEARCH_PATH
  const documentId =
    !onSearch && path.startsWith(`${KNOWLEDGE_PATH}/`) ? path.slice(KNOWLEDGE_PATH.length + 1) : null
  const onChat = !onSettings && !onKnowledge
  const settingsDirty = useRef(false)
  const onDirtyChange = useCallback((dirty: boolean) => {
    settingsDirty.current = dirty
  }, [])

  const go = (target: string) => {
    if (settingsDirty.current && !window.confirm(t('nav.discardChanges'))) return
    navigate(target)
  }

  return (
    <div className="flex h-dvh flex-col bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="flex items-center gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <h1 className="text-base font-semibold">LocalMind</h1>
        <StatusBadge />
        <nav className="ml-auto flex items-center gap-1 text-sm">
          <NavLink active={onChat} onClick={() => go('/')}>
            {t('nav.chat')}
          </NavLink>
          <NavLink active={onKnowledge} onClick={() => go(KNOWLEDGE_PATH)}>
            {t('nav.knowledge')}
          </NavLink>
          <NavLink active={onSettings} onClick={() => go(SETTINGS_PATH)}>
            {t('nav.settings')}
          </NavLink>
        </nav>
        <select
          value={locale}
          onChange={(e) => isLocale(e.target.value) && setLocale(e.target.value)}
          aria-label={t('nav.language')}
          className="rounded-lg border border-slate-300 bg-transparent px-2 py-1.5 text-sm dark:border-slate-700"
        >
          {LOCALES.map((l) => (
            <option key={l} value={l}>
              {l.toUpperCase()}
            </option>
          ))}
        </select>
        {onChat && (
          <button
            onClick={chat.reset}
            disabled={chat.messages.length === 0}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            {t('chat.new')}
          </button>
        )}
      </header>
      {onSettings ? (
        <SettingsPage onDirtyChange={onDirtyChange} />
      ) : onSearch ? (
        <SearchPage />
      ) : documentId ? (
        <DocumentPage key={documentId} id={documentId} />
      ) : onKnowledge ? (
        <KnowledgeBasePage />
      ) : (
        <ChatView
          messages={chat.messages}
          streaming={chat.streaming}
          onSend={chat.send}
          onStop={chat.stop}
          onRetry={chat.retry}
        />
      )}
    </div>
  )
}

function NavLink({ active, onClick, children }: { active: boolean; onClick: () => void; children: string }) {
  return (
    <button
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      className={
        'rounded-lg px-3 py-1.5 ' +
        (active
          ? 'bg-slate-200 font-medium dark:bg-slate-800'
          : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800')
      }
    >
      {children}
    </button>
  )
}
