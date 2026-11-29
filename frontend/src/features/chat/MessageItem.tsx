import { useState, type ReactNode } from 'react'
import { useI18n } from '../../i18n/context'
import { Markdown } from './Markdown'
import type { UiMessage } from './state'

interface Props {
  message: UiMessage
  isLast: boolean
  onRetry: () => void
}

export function MessageItem({ message, isLast, onRetry }: Props) {
  const { t, errorText } = useI18n()
  if (message.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl bg-indigo-600 px-4 py-2.5 text-white">
          {message.content}
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-2">
      {message.thinking && (
        <Thinking text={message.thinking} active={message.status === 'streaming' && !message.content} />
      )}
      {message.content ? (
        <Markdown content={message.content} />
      ) : message.status === 'streaming' && !message.thinking ? (
        <TypingIndicator />
      ) : null}

      {message.status === 'stopped' && <Note>{t('message.stopped')}</Note>}
      {message.truncated && <Note>{t('message.truncated')}</Note>}
      {message.status === 'error' && message.error && (
        <div
          role="alert"
          className="flex items-center gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200"
        >
          <span className="flex-1">{errorText(message.error.code, message.error.message)}</span>
          {message.error.retryable && isLast && (
            <button onClick={onRetry} className="font-medium underline underline-offset-2">
              {t('message.retry')}
            </button>
          )}
        </div>
      )}

      {message.content && message.status !== 'streaming' && <CopyButton text={message.content} />}
    </div>
  )
}

function Note({ children }: { children: ReactNode }) {
  return <p className="text-sm text-slate-500 dark:text-slate-400">{children}</p>
}

// Reasoning is shown as plain text, collapsed by default; the label shows whether it is still running.
function Thinking({ text, active }: { text: string; active: boolean }) {
  const { t } = useI18n()
  return (
    <details className="group rounded-lg border border-slate-200 text-sm dark:border-slate-700">
      <summary className="cursor-pointer select-none px-3 py-1.5 text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200">
        <span className={active ? 'animate-pulse' : undefined}>{active ? t('message.thinking') : t('message.thoughtProcess')}</span>
      </summary>
      <div className="max-h-64 overflow-y-auto whitespace-pre-wrap border-t border-slate-200 px-3 py-2 text-slate-600 dark:border-slate-700 dark:text-slate-300">
        {text}
      </div>
    </details>
  )
}

function TypingIndicator() {
  const { t } = useI18n()
  return (
    <div className="flex gap-1 py-2" aria-label={t('message.generating')}>
      {[0, 150, 300].map((delay) => (
        <span
          key={delay}
          className="size-2 animate-bounce rounded-full bg-slate-400"
          style={{ animationDelay: `${delay}ms` }}
        />
      ))}
    </div>
  )
}

function CopyButton({ text }: { text: string }) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      // Clipboard API is unavailable outside secure contexts; nothing useful to do.
    }
  }
  return (
    <button
      onClick={copy}
      className="self-start rounded px-1.5 py-0.5 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:hover:text-slate-200"
    >
      {copied ? t('message.copied') : t('message.copy')}
    </button>
  )
}
