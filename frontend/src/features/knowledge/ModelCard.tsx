import { useState } from 'react'
import { ApiError, downloadEmbeddingModel } from '../../api/client'
import type { KnowledgeStatus } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { formatSize } from '../documents/format'

interface Props {
  status: KnowledgeStatus
  onChange: () => void
}

/** The search model in business terms: ready, needs installing (with size), downloading. */
export function ModelCard({ status, onChange }: Props) {
  const { t, errorText } = useI18n()
  const [error, setError] = useState<ApiError | null>(null)
  const { model, rebuild } = status
  const size = model.download_size_bytes ? formatSize(model.download_size_bytes, t) : null
  const working = (status.documents.queued ?? 0) + (status.documents.indexing ?? 0)

  const install = async () => {
    const what = size ?? '?'
    if (!window.confirm(t('model.installConfirm', { name: model.name, size: what }))) return
    setError(null)
    try {
      await downloadEmbeddingModel()
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError('unexpected', '', false))
    }
    onChange()
  }

  const failed = model.download.status === 'failed' && model.state !== 'ready' && model.state !== 'downloading'
  const percent = model.download.progress
  const button =
    'rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-40'

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 text-sm dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h3 className="font-semibold">{t('model.title')}</h3>
        <span className="text-slate-500 dark:text-slate-400">{model.name}</span>
      </div>
      <div className="mt-2 flex flex-col gap-2">
        {model.state === 'ready' && (
          <p className="text-emerald-700 dark:text-emerald-400">
            {t('model.ready')}
            {working > 0 && <span className="text-slate-600 dark:text-slate-300"> {t('model.indexing', { count: working })}</span>}
          </p>
        )}
        {model.state === 'checking' && <p className="text-slate-500">{t('model.checking')}</p>}
        {model.state === 'unavailable' && <p className="text-amber-700 dark:text-amber-400">{t('model.unavailable')}</p>}
        {model.state === 'unsupported' && (
          <p className="text-red-700 dark:text-red-400">{t('model.unsupported', { name: model.name })}</p>
        )}
        {model.state === 'missing' && (
          <>
            <p>{size ? t('model.missing', { name: model.name, size }) : t('model.missingUnknownSize', { name: model.name })}</p>
            {failed && (
              <p role="alert" className="text-red-700 dark:text-red-400">
                {t('model.downloadFailed')}{' '}
                {model.download.error_code && errorText(model.download.error_code, model.download.error_message ?? '')}
              </p>
            )}
            <button onClick={() => void install()} className={`${button} self-start`}>
              {failed ? t('model.retry') : t('model.install')}
            </button>
          </>
        )}
        {model.state === 'downloading' && (
          <>
            <p>
              {t('model.downloading', {
                progress:
                  percent === null
                    ? ''
                    : `${Math.floor(percent)}% (${formatSize(model.download.completed_bytes, t)} / ${formatSize(model.download.total_bytes ?? 0, t)})`,
              })}
            </p>
            <div
              className="h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
              role="progressbar"
              aria-valuenow={Math.floor(percent ?? 0)}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-label={t('model.title')}
            >
              <div className="h-full bg-indigo-500 transition-[width]" style={{ width: `${percent ?? 0}%` }} />
            </div>
          </>
        )}
        {rebuild && (
          <p className="text-sky-700 dark:text-sky-300">
            {t('model.rebuild', { done: rebuild.indexed_chunks, total: rebuild.total_chunks })}
          </p>
        )}
        {error && (
          <p role="alert" className="text-red-700 dark:text-red-400">
            {errorText(error.code, error.message)}
          </p>
        )}
      </div>
    </section>
  )
}
