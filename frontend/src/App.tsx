import { useCallback, useRef, useState } from 'react'
import { StatusBadge } from './components/StatusBadge'
import { ChatView } from './features/chat/ChatView'
import { DocumentPage } from './features/documents/DocumentPage'
import { KNOWLEDGE_PATH, KnowledgeBasePage } from './features/documents/KnowledgeBasePage'
import { SEARCH_PATH } from './features/knowledge/format'
import { SearchPage } from './features/knowledge/SearchPage'
import { ConversationList } from './features/chat/ConversationList'
import { KnowledgeBadge } from './features/chat/KnowledgeBadge'
import { useChat } from './features/chat/useChat'
import { SettingsPage } from './features/settings/SettingsPage'
import { useI18n } from './i18n/context'
import { LOCALES, isLocale } from './i18n/translate'
import { navigate, usePathname } from './lib/navigation'

const SETTINGS_PATH = '/settings'
const CONVERSATION_PREFIX = '/c/'

export default function App() {
  const { t, locale, setLocale } = useI18n()
  const path = usePathname()
  const routeConversation = path.startsWith(CONVERSATION_PREFIX) ? path.slice(CONVERSATION_PREFIX.length) : null
  const [listVersion, setListVersion] = useState(0)
  const [historyOpen, setHistoryOpen] = useState(false)
  const onConversationCreated = useCallback((id: string) => {
    navigate(`${CONVERSATION_PREFIX}${id}`, { replace: true })
    setListVersion((v) => v + 1)
  }, [])
  const isChatPath = path === '/' || routeConversation !== null
  const chat = useChat({ conversationId: isChatPath ? routeConversation : undefined, onConversationCreated })
  const chatPath = chat.conversationId ? `${CONVERSATION_PREFIX}${chat.conversationId}` : '/'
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
          <NavLink active={onChat} onClick={() => go(chatPath)}>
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
            onClick={() => go('/')}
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
        <div className="flex min-h-0 flex-1">
          <aside
            className={
              (historyOpen ? 'flex' : 'hidden') +
              ' w-64 shrink-0 flex-col border-r border-slate-200 bg-slate-50 md:flex dark:border-slate-800 dark:bg-slate-950'
            }
          >
            <ConversationList
              activeId={chat.conversationId}
              refreshKey={`${listVersion}-${chat.streaming}`}
              onSelect={(id) => {
                setHistoryOpen(false)
                go(`${CONVERSATION_PREFIX}${id}`)
              }}
              onDeleted={(id) => id === chat.conversationId && go('/')}
            />
          </aside>
          <div className="flex min-w-0 flex-1 flex-col">
            <div className="flex items-center gap-2 px-4 pt-3">
              <button
                onClick={() => setHistoryOpen((open) => !open)}
                className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs md:hidden dark:border-slate-700"
              >
                {t('conv.show')}
              </button>
              <KnowledgeBadge refreshKey={chat.streaming} />
            </div>
            <ChatView
              messages={chat.messages}
              streaming={chat.streaming}
              onSend={chat.send}
              onStop={chat.stop}
              onRetry={chat.retry}
            />
          </div>
        </div>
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
