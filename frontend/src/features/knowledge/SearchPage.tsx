import { useRef, useState, type FormEvent } from 'react'
import { ApiError, searchKnowledge } from '../../api/client'
import type { SearchMode, SearchResponse } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { navigate } from '../../lib/navigation'
import { KNOWLEDGE_PATH } from '../documents/KnowledgeBasePage'
import { scoresLabel, sourceLabel } from './format'

const MODES: SearchMode[] = ['hybrid', 'semantic', 'keyword']
const TOP_K_OPTIONS = [3, 5, 10, 20]

/** Search playground: check what retrieval finds, independently of AI answers. */
export function SearchPage() {
  const { t, errorText } = useI18n()
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState<SearchMode>('hybrid')
  const [topK, setTopK] = useState(5)
  const [diagnostics, setDiagnostics] = useState(false)
  const [result, setResult] = useState<SearchResponse | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [loading, setLoading] = useState(false)
  const pending = useRef<AbortController | null>(null)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!query.trim()) return
    pending.current?.abort()
    const controller = new AbortController()
    pending.current = controller
    setLoading(true)
    setError(null)
    try {
      setResult(await searchKnowledge({ query, mode, top_k: topK }, controller.signal))
    } catch (err) {
      if (controller.signal.aborted) return
      setResult(null)
      setError(err instanceof ApiError ? err : new ApiError('unexpected', '', false))
    } finally {
      if (pending.current === controller) setLoading(false)
    }
  }

  const field =
    'rounded-lg border border-slate-300 bg-transparent px-3 py-2 text-sm outline-none focus:border-indigo-500 dark:border-slate-700'

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-4xl flex-col gap-5 px-4 py-6">
        <button
          onClick={() => navigate(KNOWLEDGE_PATH)}
          className="self-start text-sm text-indigo-600 hover:underline dark:text-indigo-400"
        >
          {t('doc.back')}
        </button>
        <div>
          <h2 className="text-xl font-semibold">{t('search.title')}</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{t('search.intro')}</p>
        </div>

        <form onSubmit={(e) => void submit(e)} className="flex flex-col gap-3">
          <div className="flex gap-2">
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('search.placeholder')}
              aria-label={t('search.title')}
              maxLength={1000}
              className={`${field} min-w-0 flex-1`}
            />
            <button
              type="submit"
              disabled={loading || !query.trim()}
              className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
            >
              {loading ? t('search.searching') : t('search.submit')}
            </button>
          </div>
          <details className="text-sm">
            <summary className="cursor-pointer text-slate-600 dark:text-slate-300">{t('search.advanced')}</summary>
            <div className="mt-3 flex flex-wrap items-center gap-4">
              <label className="flex items-center gap-2">
                {t('search.mode')}
                <select value={mode} onChange={(e) => setMode(e.target.value as SearchMode)} className={field}>
                  {MODES.map((m) => (
                    <option key={m} value={m}>
                      {t(`search.mode.${m}`)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex items-center gap-2">
                {t('search.topK')}
                <select value={topK} onChange={(e) => setTopK(Number(e.target.value))} className={field}>
                  {TOP_K_OPTIONS.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={diagnostics} onChange={(e) => setDiagnostics(e.target.checked)} />
                {t('search.showScores')}
              </label>
            </div>
          </details>
        </form>

        {error && (
          <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
            {errorText(error.code, error.message)}
          </p>
        )}

        {result && (
          <div className="flex flex-col gap-3">
            {result.warnings.map((w) => (
              <p key={w} className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
                {t(`search.warning.${w}`)}
              </p>
            ))}
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {t('search.results', { count: result.results.length, ms: Math.round(result.duration_ms) })}
              {diagnostics && ` · ${t('search.effectiveMode', { mode: t(`search.mode.${result.effective_mode}`) })}`}
            </p>
            {result.results.length === 0 && (
              <p className="py-6 text-center text-sm text-slate-500 dark:text-slate-400">{t('search.empty')}</p>
            )}
            <ol className="flex flex-col gap-3">
              {result.results.map((chunk, i) => {
                const source = sourceLabel(chunk, t)
                return (
                  <li
                    key={chunk.chunk_id}
                    className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
                  >
                    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                      <span className="text-xs text-slate-500">{t('search.result', { n: i + 1 })}</span>
                      <span className="font-medium">{chunk.document_name}</span>
                      {source && <span className="text-xs text-slate-500 dark:text-slate-400">{source}</span>}
                    </div>
                    <pre className="mt-2 max-h-60 overflow-y-auto font-sans text-sm whitespace-pre-wrap break-words">
                      {chunk.content}
                    </pre>
                    <div className="mt-2 flex flex-wrap items-center gap-3">
                      <button
                        onClick={() => navigate(`${KNOWLEDGE_PATH}/${chunk.document_id}`)}
                        className="text-sm text-indigo-600 hover:underline dark:text-indigo-400"
                      >
                        {t('search.open')}
                      </button>
                      {diagnostics && (
                        <span className="font-mono text-xs text-slate-500 dark:text-slate-400">{scoresLabel(chunk, t)}</span>
                      )}
                    </div>
                  </li>
                )
              })}
            </ol>
          </div>
        )}
      </div>
    </div>
  )
}
