import { useCallback, useRef, useState, type DragEvent } from 'react'
import type { DocumentIndexing, DocumentList } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { navigate } from '../../lib/navigation'
import { indexingLabel, SEARCH_PATH } from '../knowledge/format'
import { ModelCard } from '../knowledge/ModelCard'
import { useDocumentIndexing } from '../knowledge/useDocumentIndexing'
import { useKnowledgeStatus } from '../knowledge/useKnowledgeStatus'
import { ACCEPT_ATTRIBUTE, formatDate, formatSize, totalPages } from './format'
import { StatusPill } from './StatusPill'
import { PAGE_SIZE, useDocumentList } from './useDocumentList'
import { useUploads, type UploadError, type UploadItem } from './useUploads'

export const KNOWLEDGE_PATH = '/knowledge'
// Used before the first list response arrives; the server's limit replaces it.
const DEFAULT_MAX_UPLOAD_BYTES = 50 * 1024 * 1024

export function KnowledgeBasePage() {
  const { t } = useI18n()
  const list = useDocumentList()
  const knowledge = useKnowledgeStatus()
  const maxBytes = list.data?.max_upload_bytes ?? DEFAULT_MAX_UPLOAD_BYTES
  const { refresh: refreshList } = list
  const { refresh: refreshKnowledge } = knowledge
  const onUploaded = useCallback(() => {
    refreshList()
    refreshKnowledge()
  }, [refreshList, refreshKnowledge])
  const uploads = useUploads(maxBytes, t, onUploaded)
  const ids = (list.data?.items ?? []).filter((d) => d.status === 'processed').map((d) => d.id)
  const indexing = useDocumentIndexing(ids, list.data)

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-5xl flex-col gap-6 px-4 py-6">
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            <h2 className="text-xl font-semibold">{t('kb.title')}</h2>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{t('kb.intro')}</p>
          </div>
          <button
            onClick={() => navigate(SEARCH_PATH)}
            className="rounded-xl border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            {t('kb.searchLink')}
          </button>
        </div>
        {knowledge.status && <ModelCard status={knowledge.status} onChange={knowledge.refresh} />}
        <DropZone maxBytes={maxBytes} onFiles={uploads.add} />
        {uploads.items.length > 0 && <UploadList items={uploads.items} onClear={uploads.clearFinished} />}
        {list.data && <Stats data={list.data} searchReady={knowledge.status?.documents.indexed ?? null} />}
        <input
          type="search"
          value={list.query}
          onChange={(e) => list.setQuery(e.target.value)}
          placeholder={t('kb.search')}
          aria-label={t('kb.search')}
          className="w-full rounded-lg border border-slate-300 bg-transparent px-3 py-2 text-sm outline-none focus:border-indigo-500 sm:max-w-sm dark:border-slate-700"
        />
        <DocumentTable
          data={list.data}
          error={list.error ? list.error.code : null}
          errorMessage={list.error?.message ?? ''}
          search={list.search}
          indexing={indexing}
          page={list.page}
          onPage={list.setPage}
          onRetry={list.refresh}
        />
      </div>
    </div>
  )
}

function DropZone({ maxBytes, onFiles }: { maxBytes: number; onFiles: (files: FileList) => void }) {
  const { t } = useI18n()
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const onDrop = useCallback(
    (event: DragEvent) => {
      event.preventDefault()
      setOver(false)
      if (event.dataTransfer.files.length) onFiles(event.dataTransfer.files)
    },
    [onFiles],
  )
  return (
    <div
      onDragOver={(e) => {
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={onDrop}
      className={
        'flex flex-col items-center gap-1 rounded-2xl border-2 border-dashed px-4 py-8 text-center text-sm transition-colors ' +
        (over
          ? 'border-indigo-500 bg-indigo-50 dark:bg-indigo-950/40'
          : 'border-slate-300 bg-white dark:border-slate-700 dark:bg-slate-900')
      }
    >
      <p>
        {t('kb.upload.drop')}{' '}
        <button
          type="button"
          onClick={() => input.current?.click()}
          className="font-medium text-indigo-600 underline underline-offset-2 hover:text-indigo-500 dark:text-indigo-400"
        >
          {t('kb.upload.choose')}
        </button>
      </p>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        {t('kb.upload.hint', { size: formatSize(maxBytes, t) })}
      </p>
      <input
        ref={input}
        type="file"
        multiple
        accept={ACCEPT_ATTRIBUTE}
        className="hidden"
        onChange={(e) => {
          if (e.target.files?.length) onFiles(e.target.files)
          e.target.value = ''
        }}
      />
    </div>
  )
}

function useUploadErrorText() {
  const { t, errorText } = useI18n()
  return (error: UploadError): string => {
    if ('problem' in error) return t(error.problem.key, error.problem.params)
    const { api } = error
    if (api.code === 'document_duplicate' && typeof api.details.filename === 'string') {
      return t('kb.upload.duplicate', { name: api.details.filename })
    }
    if (api.code === 'file_too_large' && typeof api.details.max_bytes === 'number') {
      return t('kb.upload.tooLarge', { size: formatSize(api.details.max_bytes, t) })
    }
    return errorText(api.code, api.message)
  }
}

function UploadList({ items, onClear }: { items: UploadItem[]; onClear: () => void }) {
  const { t } = useI18n()
  const errorText = useUploadErrorText()
  const finished = items.some((item) => item.state === 'done' || item.state === 'error')
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
      <ul className="flex flex-col gap-3">
        {items.map((item) => (
          <li key={item.key} className="flex flex-col gap-1 text-sm">
            <div className="flex items-baseline gap-3">
              <span className="min-w-0 flex-1 truncate font-medium">{item.name}</span>
              <span className="shrink-0 text-xs text-slate-500">{formatSize(item.size, t)}</span>
              <span
                className={
                  'shrink-0 text-xs ' +
                  (item.state === 'error'
                    ? 'text-red-600 dark:text-red-400'
                    : item.state === 'done'
                      ? 'text-emerald-600 dark:text-emerald-400'
                      : 'text-slate-500')
                }
              >
                {item.state === 'done'
                  ? t('kb.upload.done')
                  : item.state === 'error'
                    ? ''
                    : `${t('kb.upload.uploading')} ${Math.round(item.progress * 100)}%`}
              </span>
            </div>
            {(item.state === 'uploading' || item.state === 'queued') && (
              <div
                className="h-1.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
                role="progressbar"
                aria-valuenow={Math.round(item.progress * 100)}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-label={item.name}
              >
                <div className="h-full bg-indigo-500 transition-[width]" style={{ width: `${item.progress * 100}%` }} />
              </div>
            )}
            {item.error && (
              <span role="alert" className="text-xs text-red-600 dark:text-red-400">
                {errorText(item.error)}
              </span>
            )}
          </li>
        ))}
      </ul>
      {finished && (
        <button
          onClick={onClear}
          className="mt-3 text-xs text-slate-500 underline underline-offset-2 hover:text-slate-700 dark:hover:text-slate-300"
        >
          {t('kb.upload.clear')}
        </button>
      )}
    </section>
  )
}

function Stats({ data, searchReady }: { data: DocumentList; searchReady: number | null }) {
  const { t } = useI18n()
  const { stats } = data
  const tiles: [string, number, string][] = [
    [t('kb.stats.total'), stats.total, ''],
    [t('kb.stats.searchReady'), searchReady ?? 0, 'text-emerald-700 dark:text-emerald-400'],
    [t('kb.stats.inProgress'), stats.uploaded + stats.processing, 'text-sky-700 dark:text-sky-400'],
    [t('kb.stats.failed'), stats.failed, stats.failed ? 'text-red-700 dark:text-red-400' : ''],
  ]
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5">
      {tiles.map(([label, value, color]) => (
        <div key={label} className="rounded-xl border border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900">
          <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
          <dd className={`text-2xl font-semibold tabular-nums ${color}`}>{value}</dd>
        </div>
      ))}
    </dl>
  )
}

interface TableProps {
  data: DocumentList | null
  indexing: Record<string, DocumentIndexing>
  error: string | null
  errorMessage: string
  search: string
  page: number
  onPage: (page: number) => void
  onRetry: () => void
}

function DocumentTable({ data, indexing, error, errorMessage, search, page, onPage, onRetry }: TableProps) {
  const { t, locale, errorText } = useI18n()
  if (error && !data) {
    return (
      <div role="alert" className="flex items-center gap-3 text-sm text-red-700 dark:text-red-300">
        <span>
          {t('kb.loadFailed')} {errorText(error, errorMessage)}
        </span>
        <button onClick={onRetry} className="font-medium underline underline-offset-2">
          {t('kb.retry')}
        </button>
      </div>
    )
  }
  if (!data) return <p className="text-sm text-slate-500">{t('kb.loading')}</p>
  if (data.items.length === 0) {
    return (
      <p className="py-8 text-center text-sm text-slate-500 dark:text-slate-400">
        {search ? t('kb.noResults', { query: search }) : t('kb.empty')}
      </p>
    )
  }
  const pages = totalPages(data.total, PAGE_SIZE)
  return (
    <div className="flex flex-col gap-3">
      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-slate-200 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
            <tr>
              <th className="px-4 py-2.5 font-medium">{t('kb.col.name')}</th>
              <th className="px-4 py-2.5 text-right font-medium">{t('kb.col.size')}</th>
              <th className="px-4 py-2.5 text-right font-medium">{t('kb.col.parts')}</th>
              <th className="hidden px-4 py-2.5 font-medium md:table-cell">{t('kb.col.uploaded')}</th>
              <th className="hidden px-4 py-2.5 font-medium sm:table-cell">{t('kb.col.search')}</th>
              <th className="px-4 py-2.5 font-medium">{t('kb.col.status')}</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((doc) => (
              <tr
                key={doc.id}
                className="cursor-pointer border-b border-slate-100 last:border-0 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50"
                onClick={() => navigate(`${KNOWLEDGE_PATH}/${doc.id}`)}
              >
                <td className="max-w-xs px-4 py-2.5">
                  <a
                    href={`${KNOWLEDGE_PATH}/${doc.id}`}
                    onClick={(e) => e.preventDefault()}
                    className="block truncate font-medium"
                    title={doc.filename}
                  >
                    {doc.filename}
                  </a>
                </td>
                <td className="px-4 py-2.5 text-right whitespace-nowrap tabular-nums">{formatSize(doc.file_size, t)}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{doc.status === 'processed' ? doc.chunk_count : '—'}</td>
                <td className="hidden px-4 py-2.5 whitespace-nowrap text-slate-500 md:table-cell">
                  {formatDate(doc.created_at, locale)}
                </td>
                <td className="hidden px-4 py-2.5 whitespace-nowrap text-xs sm:table-cell">
                  {doc.status === 'processed' && indexing[doc.id] ? (
                    <span className={indexing[doc.id].indexing_status === 'failed' ? 'text-red-700 dark:text-red-400' : ''}>
                      {indexingLabel(indexing[doc.id], t)}
                    </span>
                  ) : (
                    <span className="text-slate-400">—</span>
                  )}
                </td>
                <td className="px-4 py-2.5">
                  <StatusPill status={doc.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="flex items-center justify-end gap-3 text-sm">
          <button
            disabled={page === 0}
            onClick={() => onPage(page - 1)}
            className="rounded-lg border border-slate-300 px-3 py-1.5 disabled:opacity-40 dark:border-slate-700"
          >
            {t('kb.prev')}
          </button>
          <span className="text-slate-500">{t('kb.page', { page: page + 1, pages })}</span>
          <button
            disabled={page + 1 >= pages}
            onClick={() => onPage(page + 1)}
            className="rounded-lg border border-slate-300 px-3 py-1.5 disabled:opacity-40 dark:border-slate-700"
          >
            {t('kb.next')}
          </button>
        </div>
      )}
    </div>
  )
}
