import { useCallback, useRef, useState, type DragEvent } from 'react'
import { bulkDocuments, listCollections } from '../../api/client'
import type { BulkAction, BulkRequest, BulkResult, Collection, DocumentIndexing, DocumentList } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { navigate } from '../../lib/navigation'
import { Button, ErrorNote, Notice } from '../admin/ui'
import { useAction, useLoad } from '../admin/hooks'
import { useConfirm } from '../admin/useConfirm'
import { indexingLabel, SEARCH_PATH } from '../knowledge/format'
import { ModelCard } from '../knowledge/ModelCard'
import { useDocumentIndexing } from '../knowledge/useDocumentIndexing'
import { useKnowledgeStatus } from '../knowledge/useKnowledgeStatus'
import { ACCEPT_ATTRIBUTE, formatDate, formatSize, totalPages } from './format'
import { StatusPill } from './StatusPill'
import { KNOWLEDGE_PATH } from './paths'
import { PAGE_SIZE, useDocumentList, type ListFilters } from './useDocumentList'
import { useUploads, type UploadError, type UploadItem } from './useUploads'

export { KNOWLEDGE_PATH } from './paths'
// Used before the first list response arrives; the server's limit replaces it.
const DEFAULT_MAX_UPLOAD_BYTES = 50 * 1024 * 1024

export function KnowledgeBasePage() {
  const { t } = useI18n()
  const list = useDocumentList()
  const knowledge = useKnowledgeStatus()
  const collections = useLoad(listCollections)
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
  const [selected, setSelected] = useState<Set<string>>(new Set())
  // "All documents matching the filters", not only the selected ones on this page.
  const [allMatching, setAllMatching] = useState(false)
  const clearSelection = () => {
    setSelected(new Set())
    setAllMatching(false)
  }
  const setFilters = (filters: ListFilters) => {
    clearSelection()
    list.setFilters(filters)
  }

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
        <Filters
          query={list.query}
          onQuery={(q) => {
            clearSelection()
            list.setQuery(q)
          }}
          filters={list.filters}
          onFilters={setFilters}
          collections={collections.data ?? []}
        />
        {(selected.size > 0 || allMatching) && list.data && (
          <BulkBar
            count={allMatching ? list.data.total : selected.size}
            pageFull={selected.size === list.data.items.length && list.data.total > list.data.items.length}
            allMatching={allMatching}
            onAllMatching={() => setAllMatching(true)}
            request={(action, collectionId) => ({
              action,
              ...(allMatching
                ? { filter: { q: list.search || undefined, ...list.filters } }
                : { document_ids: [...selected] }),
              ...(collectionId ? { collection_id: collectionId } : {}),
            })}
            collections={collections.data ?? []}
            onDone={() => {
              clearSelection()
              list.refresh()
              collections.refresh()
              knowledge.refresh()
            }}
            onClear={clearSelection}
          />
        )}
        <DocumentTable
          data={list.data}
          error={list.error ? list.error.code : null}
          errorMessage={list.error?.message ?? ''}
          search={list.search}
          filtered={Object.values(list.filters).some((v) => v !== undefined)}
          indexing={indexing}
          collections={collections.data ?? []}
          selected={selected}
          allMatching={allMatching}
          onSelect={(next) => {
            setAllMatching(false)
            setSelected(next)
          }}
          page={list.page}
          onPage={(page) => {
            clearSelection()
            list.setPage(page)
          }}
          onRetry={list.refresh}
        />
      </div>
    </div>
  )
}

function Filters({
  query,
  onQuery,
  filters,
  onFilters,
  collections,
}: {
  query: string
  onQuery: (q: string) => void
  filters: ListFilters
  onFilters: (filters: ListFilters) => void
  collections: Collection[]
}) {
  const { t } = useI18n()
  const select =
    'rounded-lg border border-slate-300 bg-transparent px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900'
  return (
    <div className="flex flex-wrap gap-2">
      <input
        type="search"
        value={query}
        onChange={(e) => onQuery(e.target.value)}
        placeholder={t('kb.search')}
        aria-label={t('kb.search')}
        className="w-full rounded-lg border border-slate-300 bg-transparent px-3 py-2 text-sm outline-none focus:border-indigo-500 sm:w-64 dark:border-slate-700"
      />
      <select
        aria-label={t('kb.filter.status')}
        value={filters.status ?? ''}
        onChange={(e) => onFilters({ ...filters, status: (e.target.value || undefined) as ListFilters['status'] })}
        className={select}
      >
        <option value="">{t('kb.filter.anyStatus')}</option>
        {(['processed', 'uploaded', 'processing', 'failed'] as const).map((status) => (
          <option key={status} value={status}>
            {t(`kb.status.${status}`)}
          </option>
        ))}
      </select>
      <select
        aria-label={t('kb.filter.availability')}
        value={filters.enabled === undefined ? '' : String(filters.enabled)}
        onChange={(e) =>
          onFilters({ ...filters, enabled: e.target.value === '' ? undefined : e.target.value === 'true' })
        }
        className={select}
      >
        <option value="">{t('kb.filter.anyAvailability')}</option>
        <option value="true">{t('kb.filter.enabled')}</option>
        <option value="false">{t('kb.filter.disabled')}</option>
      </select>
      <select
        aria-label={t('kb.filter.collection')}
        value={filters.collection ?? ''}
        onChange={(e) => onFilters({ ...filters, collection: e.target.value || undefined })}
        className={select}
      >
        <option value="">{t('kb.filter.anyCollection')}</option>
        <option value="none">{t('kb.filter.noCollection')}</option>
        {collections.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </select>
    </div>
  )
}

const BULK_ACTIONS = ['enable', 'disable', 'reprocess', 'retry', 'cancel'] as const

function BulkBar({
  count,
  pageFull,
  allMatching,
  onAllMatching,
  request,
  collections,
  onDone,
  onClear,
}: {
  count: number
  pageFull: boolean
  allMatching: boolean
  onAllMatching: () => void
  request: (action: BulkAction, collectionId?: string) => BulkRequest
  collections: Collection[]
  onDone: () => void
  onClear: () => void
}) {
  const { t, errorText } = useI18n()
  const action = useAction()
  const { confirm, dialog } = useConfirm()
  const [result, setResult] = useState<BulkResult | null>(null)
  const [collection, setCollection] = useState('')

  const run = async (bulk: BulkAction, collectionId?: string) => {
    if (bulk === 'delete') {
      const ok = await confirm({
        title: t('kb.bulk.deleteTitle', { count }),
        body: t('kb.bulk.deleteBody'),
        confirmLabel: t('kb.bulk.delete'),
        danger: true,
      })
      if (!ok) return
    }
    setResult(null)
    const ok = await action.run(bulk, async () => setResult(await bulkDocuments(request(bulk, collectionId))))
    if (ok) onDone()
  }

  return (
    <section className="flex flex-col gap-2 rounded-2xl border border-indigo-200 bg-indigo-50 p-3 text-sm dark:border-indigo-900 dark:bg-indigo-950/40">
      {dialog}
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{t('kb.bulk.selected', { count })}</span>
        {pageFull && !allMatching && (
          <button onClick={onAllMatching} className="text-indigo-700 underline underline-offset-2 dark:text-indigo-300">
            {t('kb.bulk.selectAll')}
          </button>
        )}
        <button onClick={onClear} className="text-slate-600 underline underline-offset-2 dark:text-slate-300">
          {t('kb.bulk.clear')}
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {BULK_ACTIONS.map((bulk) => (
          <Button key={bulk} small busy={action.busy === bulk} disabled={action.busy !== null} onClick={() => void run(bulk)}>
            {t(`kb.bulk.${bulk}`)}
          </Button>
        ))}
        <Button small tone="danger" busy={action.busy === 'delete'} disabled={action.busy !== null} onClick={() => void run('delete')}>
          {t('kb.bulk.delete')}
        </Button>
        {collections.length > 0 && (
          <span className="flex flex-wrap items-center gap-2">
            <select
              aria-label={t('kb.filter.collection')}
              value={collection}
              onChange={(e) => setCollection(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
            >
              <option value="">{t('kb.bulk.chooseCollection')}</option>
              {collections.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <Button
              small
              disabled={!collection || action.busy !== null}
              busy={action.busy === 'add_to_collection'}
              onClick={() => void run('add_to_collection', collection)}
            >
              {t('kb.bulk.addToCollection')}
            </Button>
            <Button
              small
              disabled={!collection || action.busy !== null}
              busy={action.busy === 'remove_from_collection'}
              onClick={() => void run('remove_from_collection', collection)}
            >
              {t('kb.bulk.removeFromCollection')}
            </Button>
          </span>
        )}
      </div>
      {action.error !== null && <ErrorNote error={action.error} />}
      {result && (
        <Notice tone={result.failed.length ? 'warning' : 'success'}>
          {t('kb.bulk.result', { done: result.succeeded, failed: result.failed.length })}
          {result.failed.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-xs">
              {[...new Set(result.failed.map((f) => errorText(f.code, f.message)))].map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
          )}
        </Notice>
      )}
    </section>
  )
}

export function DropZone({ maxBytes, onFiles }: { maxBytes: number; onFiles: (files: FileList) => void }) {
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

export function UploadList({ items, onClear }: { items: UploadItem[]; onClear: () => void }) {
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
    [t('kb.stats.disabled'), stats.disabled, ''],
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
  collections: Collection[]
  error: string | null
  errorMessage: string
  search: string
  filtered: boolean
  selected: Set<string>
  allMatching: boolean
  onSelect: (selected: Set<string>) => void
  page: number
  onPage: (page: number) => void
  onRetry: () => void
}

function DocumentTable({
  data,
  indexing,
  collections,
  error,
  errorMessage,
  search,
  filtered,
  selected,
  allMatching,
  onSelect,
  page,
  onPage,
  onRetry,
}: TableProps) {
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
        {search ? t('kb.noResults', { query: search }) : filtered ? t('kb.noMatches') : t('kb.empty')}
      </p>
    )
  }
  const pages = totalPages(data.total, PAGE_SIZE)
  const names = new Map(collections.map((c) => [c.id, c.name]))
  const pageIds = data.items.map((d) => d.id)
  const allOnPage = allMatching || pageIds.every((id) => selected.has(id))
  const toggle = (id: string) => {
    const next = new Set(allMatching ? pageIds : selected)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    onSelect(next)
  }
  return (
    <div className="flex flex-col gap-3">
      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-slate-200 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
            <tr>
              <th className="w-8 py-2.5 pl-4">
                <input
                  type="checkbox"
                  aria-label={t('kb.bulk.selectPage')}
                  checked={allOnPage}
                  onChange={() => onSelect(allOnPage ? new Set() : new Set(pageIds))}
                />
              </th>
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
                <td className="py-2.5 pl-4" onClick={(e) => e.stopPropagation()}>
                  <input
                    type="checkbox"
                    aria-label={t('kb.bulk.select', { name: doc.filename })}
                    checked={allMatching || selected.has(doc.id)}
                    onChange={() => toggle(doc.id)}
                  />
                </td>
                <td className="max-w-xs px-4 py-2.5">
                  <a
                    href={`${KNOWLEDGE_PATH}/${doc.id}`}
                    onClick={(e) => e.preventDefault()}
                    className={'block truncate font-medium ' + (doc.enabled ? '' : 'text-slate-400 line-through')}
                    title={doc.filename}
                  >
                    {doc.filename}
                  </a>
                  {(!doc.enabled || doc.collection_ids.length > 0) && (
                    <span className="mt-0.5 flex flex-wrap gap-1">
                      {!doc.enabled && (
                        <span className="rounded bg-slate-200 px-1.5 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          {t('kb.disabled')}
                        </span>
                      )}
                      {doc.collection_ids.map((id) => (
                        <span
                          key={id}
                          className="rounded bg-indigo-50 px-1.5 text-xs text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200"
                        >
                          {names.get(id) ?? '…'}
                        </span>
                      ))}
                    </span>
                  )}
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
