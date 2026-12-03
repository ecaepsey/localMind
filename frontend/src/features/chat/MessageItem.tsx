import { useState, type ReactNode } from 'react'
import type { CitationInfo, SourceRef } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { citedSources, findSource } from './citations'
import { Markdown } from './Markdown'
import { SourcePreview } from './SourcePreview'
import type { UiMessage } from './state'

interface Props {
  message: UiMessage
  isLast: boolean
  onRetry: () => void
}

export function MessageItem({ message, isLast, onRetry }: Props) {
  const { t, errorText } = useI18n()
  const [preview, setPreview] = useState<CitationInfo | SourceRef | null>(null)
  const openSource = (sourceId: string) => {
    const source = findSource(sourceId, message.citations, message.sources)
    if (source) setPreview(source)
  }
  if (message.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl bg-indigo-600 px-4 py-2.5 text-white">
          {message.content}
        </div>
      </div>
    )
  }

  const knowledge = message.knowledgeMode !== undefined && message.knowledgeMode !== 'general'
  const sources = citedSources(message.citations)
  return (
    <div className="flex flex-col gap-2">
      {knowledge && <RetrievalNote message={message} />}
      {message.regenerating && <Note>{t('rag.regenerating')}</Note>}
      {message.thinking && (
        <Thinking text={message.thinking} active={message.status === 'streaming' && !message.content} />
      )}
      {message.content ? (
        <Markdown content={message.content} onCite={knowledge ? openSource : undefined} />
      ) : message.status === 'streaming' && !message.thinking && message.retrieval?.status !== 'started' ? (
        <TypingIndicator />
      ) : null}

      {message.status === 'complete' && message.unsupported && (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
          {message.validation === 'no_sources' ? t('rag.noSources') : t('rag.unsupported')}
        </p>
      )}
      {sources.length > 0 && <SourceList sources={sources} onOpen={setPreview} />}
      {preview && <SourcePreview source={preview} onClose={() => setPreview(null)} />}

      {message.status === 'stopped' && <Note>{t('message.stopped')}</Note>}
      {message.status === 'interrupted' && (
        <div className="flex items-center gap-3 text-sm text-slate-500 dark:text-slate-400">
          <span>{t('message.interrupted')}</span>
          {isLast && (
            <button onClick={onRetry} className="font-medium underline underline-offset-2">
              {t('message.retry')}
            </button>
          )}
        </div>
      )}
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

const RETRIEVAL_NOTES = {
  empty: 'rag.empty',
  unavailable: 'rag.unavailable',
  failed: 'rag.failed',
  fallback: 'rag.fallback',
} as const

function RetrievalNote({ message }: { message: UiMessage }) {
  const { t } = useI18n()
  const status = message.retrieval?.status
  if (status === 'started') {
    return <p className="animate-pulse text-sm text-slate-500 dark:text-slate-400">{t('rag.searching')}</p>
  }
  // A successful search shows up as the source list. "Nothing found" is covered by the
  // unsupported-answer warning in Company knowledge mode.
  if (!status || !(status in RETRIEVAL_NOTES)) return null
  if (status === 'empty' && message.unsupported) return null
  return <Note>{t(RETRIEVAL_NOTES[status as keyof typeof RETRIEVAL_NOTES])}</Note>
}

function SourceList({ sources, onOpen }: { sources: CitationInfo[]; onOpen: (source: CitationInfo) => void }) {
  const { t } = useI18n()
  return (
    <div className="rounded-xl border border-slate-200 px-3 py-2 text-sm dark:border-slate-700">
      <p className="mb-1 text-xs font-medium text-slate-500 dark:text-slate-400">{t('rag.sources')}</p>
      <ol className="flex flex-col gap-1">
        {sources.map((s) => (
          <li key={s.source_id}>
            <button onClick={() => onOpen(s)} className="flex w-full gap-2 text-left hover:underline">
              <span className="shrink-0 font-semibold text-indigo-700 dark:text-indigo-300">[{s.number}]</span>
              <span className="min-w-0">
                <span className={s.availability === 'deleted' ? 'text-slate-400 line-through' : ''}>
                  {s.document_name}
                </span>
                <span className="text-slate-500 dark:text-slate-400">
                  {s.page_start !== null &&
                    ` — ${
                      s.page_end !== null && s.page_end !== s.page_start
                        ? t('source.pages', { from: s.page_start, to: s.page_end })
                        : t('source.page', { page: s.page_start })
                    }`}
                  {s.section_title && ` — ${s.section_title}`}
                </span>
              </span>
            </button>
          </li>
        ))}
      </ol>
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
