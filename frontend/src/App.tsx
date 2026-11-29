import { useCallback, useRef } from 'react'
import { StatusBadge } from './components/StatusBadge'
import { ChatView } from './features/chat/ChatView'
import { useChat } from './features/chat/useChat'
import { SettingsPage } from './features/settings/SettingsPage'
import { navigate, usePathname } from './lib/navigation'

const SETTINGS_PATH = '/settings'

export default function App() {
  const chat = useChat()
  const path = usePathname()
  const onSettings = path === SETTINGS_PATH
  const settingsDirty = useRef(false)
  const onDirtyChange = useCallback((dirty: boolean) => {
    settingsDirty.current = dirty
  }, [])

  const go = (target: string) => {
    if (settingsDirty.current && !window.confirm('Discard unsaved settings changes?')) return
    navigate(target)
  }

  return (
    <div className="flex h-dvh flex-col bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="flex items-center gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <h1 className="text-base font-semibold">LocalMind</h1>
        <StatusBadge />
        <nav className="ml-auto flex items-center gap-1 text-sm">
          <NavLink active={!onSettings} onClick={() => go('/')}>
            Chat
          </NavLink>
          <NavLink active={onSettings} onClick={() => go(SETTINGS_PATH)}>
            Settings
          </NavLink>
        </nav>
        {!onSettings && (
          <button
            onClick={chat.reset}
            disabled={chat.messages.length === 0}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            New conversation
          </button>
        )}
      </header>
      {onSettings ? (
        <SettingsPage onDirtyChange={onDirtyChange} />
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
