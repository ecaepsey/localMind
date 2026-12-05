import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { getDesktopInfo, getSetupState, listAssistants, quitApp } from './api/client'
import type { DesktopInfo } from './api/types'
import { StatusBadge } from './components/StatusBadge'
import { AdminLayout } from './features/admin/AdminLayout'
import { adminSection, ADMIN_PATHS } from './features/admin/paths'
import { AssistantsPage } from './features/admin/AssistantsPage'
import { BackupPage } from './features/admin/BackupPage'
import { CollectionsPage } from './features/admin/CollectionsPage'
import { DashboardPage } from './features/admin/DashboardPage'
import { HealthPage } from './features/admin/HealthPage'
import { JobsPage } from './features/admin/JobsPage'
import { useLoad } from './features/admin/hooks'
import { Loading } from './features/admin/ui'
import { useConfirm } from './features/admin/useConfirm'
import { AssistantPicker } from './features/chat/AssistantPicker'
import { ChatView } from './features/chat/ChatView'
import { DocumentPage } from './features/documents/DocumentPage'
import { KNOWLEDGE_PATH, KnowledgeBasePage } from './features/documents/KnowledgeBasePage'
import { SEARCH_PATH } from './features/knowledge/format'
import { SearchPage } from './features/knowledge/SearchPage'
import { ConversationList } from './features/chat/ConversationList'
import { KnowledgeBadge } from './features/chat/KnowledgeBadge'
import { useChat } from './features/chat/useChat'
import { SettingsPage } from './features/settings/SettingsPage'
import { SETUP_PATH } from './features/setup/format'
import { SetupWizard } from './features/setup/SetupWizard'
import { useI18n } from './i18n/context'
import { LOCALES, isLocale } from './i18n/translate'
import { navigate, usePathname } from './lib/navigation'

const CONVERSATION_PREFIX = '/c/'

/**
 * A new installation goes through the setup wizard first (Phase 7); the installed app can be
 * quit from the header.
 */
export default function App() {
  const { t } = useI18n()
  const setup = useLoad(getSetupState)
  const desktop = useLoad(getDesktopInfo)
  const [stopped, setStopped] = useState(false)
  const completed = setup.data?.completed
  useEffect(() => {
    if (completed && window.location.pathname === SETUP_PATH) navigate('/', { replace: true })
  }, [completed])
  if (stopped) {
    return (
      <Shell>
        <div className="m-auto max-w-md p-6 text-center">
          <h2 className="text-lg font-semibold">{t('desktop.stopped')}</h2>
          <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">{t('desktop.stoppedHint')}</p>
        </div>
      </Shell>
    )
  }
  if (!setup.data) {
    return <Shell>{setup.error === null ? <Loading /> : <MainApp desktop={desktop.data} onQuit={() => setStopped(true)} />}</Shell>
  }
  if (!setup.data.completed) {
    return (
      <Shell>
        <SetupWizard
          initialStep={setup.data.step}
          onDone={() => {
            navigate('/', { replace: true })
            setup.refresh()
          }}
        />
      </Shell>
    )
  }
  return <MainApp desktop={desktop.data} onQuit={() => setStopped(true)} />
}

function Shell({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-dvh flex-col bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="flex items-center gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <h1 className="text-base font-semibold">LocalMind</h1>
      </header>
      {children}
    </div>
  )
}

function MainApp({ desktop, onQuit }: { desktop: DesktopInfo | null; onQuit: () => void }) {
  const { t, locale, setLocale } = useI18n()
  const { confirm, dialog } = useConfirm()
  const path = usePathname()
  const routeConversation = path.startsWith(CONVERSATION_PREFIX) ? path.slice(CONVERSATION_PREFIX.length) : null
  const [listVersion, setListVersion] = useState(0)
  const [historyOpen, setHistoryOpen] = useState(false)
  const onConversationCreated = useCallback((id: string) => {
    navigate(`${CONVERSATION_PREFIX}${id}`, { replace: true })
    setListVersion((v) => v + 1)
  }, [])
  const isChatPath = path === '/' || routeConversation !== null
  const assistants = useLoad(listAssistants)
  const [chosenAssistant, setChosenAssistant] = useState<number | null>(null)
  const chat = useChat({
    conversationId: isChatPath ? routeConversation : undefined,
    onConversationCreated,
    assistantId: chosenAssistant,
  })
  const chatPath = chat.conversationId ? `${CONVERSATION_PREFIX}${chat.conversationId}` : '/'
  const section = adminSection(path)
  const onSearch = path === SEARCH_PATH
  const documentId =
    !onSearch && path.startsWith(`${KNOWLEDGE_PATH}/`) ? path.slice(KNOWLEDGE_PATH.length + 1) : null
  const onChat = section === null
  // The assistant of the conversation shown, or the one chosen for a new conversation.
  const assistantList = assistants.data ?? []
  const defaultAssistant = assistantList.find((a) => a.is_default) ?? null
  const currentAssistant =
    assistantList.find((a) => a.id === (chat.messages.length ? chat.assistantId : chosenAssistant)) ?? defaultAssistant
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
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <h1 className="text-base font-semibold">LocalMind</h1>
        <StatusBadge />
        <nav className="ml-auto flex items-center gap-1 text-sm">
          <NavLink active={onChat} onClick={() => go(chatPath)}>
            {t('nav.chat')}
          </NavLink>
          <NavLink active={!onChat} onClick={() => go(ADMIN_PATHS.dashboard)}>
            {t('nav.admin')}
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
        {desktop?.managed && (
          <button
            onClick={async () => {
              const ok = await confirm({
                title: t('desktop.quitTitle'),
                body: t('desktop.quitBody'),
                confirmLabel: t('desktop.quit'),
              })
              if (ok) {
                await quitApp().catch(() => undefined)
                onQuit()
              }
            }}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            {t('desktop.quit')}
          </button>
        )}
        {dialog}
        {onChat && (
          <button
            onClick={() => {
              assistants.refresh()
              go('/')
            }}
            disabled={chat.messages.length === 0}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            {t('chat.new')}
          </button>
        )}
      </header>
      {section !== null ? (
        <AdminLayout section={section} onNavigate={go}>
          {section === 'settings' ? (
            <SettingsPage onDirtyChange={onDirtyChange} onNavigate={go} />
          ) : onSearch ? (
            <SearchPage />
          ) : documentId ? (
            <DocumentPage key={documentId} id={documentId} />
          ) : section === 'documents' ? (
            <KnowledgeBasePage />
          ) : section === 'collections' ? (
            <CollectionsPage onNavigate={go} />
          ) : section === 'assistants' ? (
            <AssistantsPage />
          ) : section === 'jobs' ? (
            <JobsPage onNavigate={go} />
          ) : section === 'health' ? (
            <HealthPage onNavigate={go} />
          ) : section === 'backup' ? (
            <BackupPage />
          ) : (
            <DashboardPage onNavigate={go} />
          )}
        </AdminLayout>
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
              <AssistantPicker
                assistants={assistantList}
                current={currentAssistant}
                locked={chat.messages.length > 0}
                onChoose={setChosenAssistant}
              />
              <KnowledgeBadge refreshKey={chat.streaming} assistant={currentAssistant} />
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
        'whitespace-nowrap rounded-lg px-2 py-1.5 sm:px-3 ' +
        (active
          ? 'bg-slate-200 font-medium dark:bg-slate-800'
          : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800')
      }
    >
      {children}
    </button>
  )
}
