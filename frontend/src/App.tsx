import { StatusBadge } from './components/StatusBadge'
import { ChatView } from './features/chat/ChatView'
import { useChat } from './features/chat/useChat'

export default function App() {
  const chat = useChat()

  return (
    <div className="flex h-dvh flex-col bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <header className="flex items-center gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
        <h1 className="text-base font-semibold">LocalMind</h1>
        <StatusBadge />
        <button
          onClick={chat.reset}
          disabled={chat.messages.length === 0}
          className="ml-auto rounded-lg border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          New conversation
        </button>
      </header>
      <ChatView
        messages={chat.messages}
        streaming={chat.streaming}
        onSend={chat.send}
        onStop={chat.stop}
        onRetry={chat.retry}
      />
    </div>
  )
}
