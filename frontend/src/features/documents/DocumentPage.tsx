import { useCallback, useEffect, useState, type ReactNode } from 'react'
import {
  ApiError,
  deleteDocument,
  getDocument,
  getDocumentChunks,
  reindexDocument,
  reprocessDocument,
  retryDocument,
} from '../../api/client'
import type { DocumentChunk, DocumentDetail, DocumentIndexing } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { navigate } from '../../lib/navigation'
import { indexingLabel } from '../knowledge/format'
import { useDocumentIndexing } from '../knowledge/useDocumentIndexing'
import { formatDate, formatSize, isPending } from './format'
import { KNOWLEDGE_PATH } from './KnowledgeBasePage'
import { ManageDocument } from './ManageDocument'
import { useConfirm } from '../admin/useConfirm'
import { StatusPill } from './StatusPill'

const POLL_MS = 2000
const CHUNK_PAGE = 20

export function DocumentPage({ id }: { id: string }) {
  const { t, locale, errorText } = useI18n()
  const [doc, setDoc] = useState<DocumentDetail | null>(null)
  const [loadError, setLoadError] = useState<ApiError | null>(null)
  const [actionError, setActionError] = useState<ApiError | null>(null)
  const [busy, setBusy] = useState(false)
  const [version, setVersion] = useState(0)
  const reload = useCallback(() => setVersion((v) => v + 1), [])
  const { confirm, dialog } = useConfirm()

  useEffect(() => {
    const controller = new AbortController()
    getDocument(id, controller.signal)
      .then((value) => {
        setDoc(value)
        setLoadError(null)
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setLoadError(err instanceof ApiError ? err : new ApiError('unexpected', '', false))
      })
    return () => controller.abort()
  }, [id, version])

  const indexingMap = useDocumentIndexing(doc?.status === 'processed' ? [id] : [], version)
  const indexingItem = indexingMap[id] as DocumentIndexing | undefined
  const pending = doc ? isPending(doc.status) : false
  useEffect(() => {
    if (!pending) return
    const timer = setInterval(reload, POLL_MS)
    return () => clearInterval(timer)
  }, [pending, reload])

  const run = async (action: () => Promise<unknown>, after?: () => void) => {
    setBusy(true)
    setActionError(null)
    try {
      await action()
      if (after) after()
      else reload()
    } catch (err) {
      setActionError(err instanceof ApiError ? err : new ApiError('unexpected', '', false))
    } finally {
      setBusy(false)
    }
  }

  const back = (
    <button onClick={() => navigate(KNOWLEDGE_PATH)} className="self-start text-sm text-indigo-600 hover:underline dark:text-indigo-400">
      {t('doc.back')}
    </button>
  )

  if (!doc) {
    return (
      <Page>
        {back}
        {loadError ? (
          <div role="alert" className="flex items-center gap-3 text-sm text-red-700 dark:text-red-300">
            <span>
              {t('doc.loadFailed')} {errorText(loadError.code, loadError.message)}
            </span>
            <button onClick={reload} className="font-medium underline underline-offset-2">
              {t('kb.retry')}
            </button>
          </div>
        ) : (
          <p className="text-sm text-slate-500">{t('kb.loading')}</p>
        )}
      </Page>
    )
  }

  const buttonClass =
    'rounded-xl border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800'

  return (
    <Page>
      {back}
      <div className="flex flex-wrap items-start gap-3">
        <h2 className={'min-w-0 flex-1 text-xl font-semibold break-words ' + (doc.enabled ? '' : 'text-slate-400')}>
          {doc.filename}
        </h2>
        {!doc.enabled && (
          <span className="rounded-full bg-slate-200 px-2 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
            {t('kb.disabled')}
          </span>
        )}
        <StatusPill status={doc.status} />
      </div>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 rounded-2xl border border-slate-200 bg-white p-5 text-sm sm:grid-cols-3 dark:border-slate-800 dark:bg-slate-900">
        <Fact label={t('doc.size')}>{formatSize(doc.file_size, t)}</Fact>
        <Fact label={t('doc.uploaded')}>{formatDate(doc.created_at, locale)}</Fact>
        <Fact label={t('doc.processed')}>{doc.processed_at ? formatDate(doc.processed_at, locale) : '—'}</Fact>
        {doc.page_count !== null && <Fact label={t('doc.pages')}>{doc.page_count}</Fact>}
        <Fact label={t('doc.parts')}>{doc.status === 'processed' ? doc.chunk_count : '—'}</Fact>
        {indexingItem && <Fact label={t('doc.search')}>{indexingLabel(indexingItem, t)}</Fact>}
      </dl>
      {indexingItem?.indexing_status === 'failed' && (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
          <span className="flex-1">{errorText(indexingItem.error_code ?? 'embedding_failed', indexingItem.error_message ?? '')}</span>
          <button
            disabled={busy}
            onClick={() => void run(() => reindexDocument(doc.id))}
            className="font-medium underline underline-offset-2"
          >
            {t('doc.reindex')}
          </button>
        </div>
      )}

      {pending && <p className="text-sm text-sky-700 dark:text-sky-300">{t('doc.waiting')}</p>}
      {doc.status === 'failed' && doc.error_code && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
          <p className="font-medium">{t('doc.failedTitle')}</p>
          <p className="mt-1">{errorText(doc.error_code, doc.error_message ?? '')}</p>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {doc.status === 'failed' && (
          <button disabled={busy} onClick={() => void run(() => retryDocument(doc.id))} className={buttonClass}>
            {t('doc.retry')}
          </button>
        )}
        {(doc.status === 'processed' || doc.status === 'failed') && (
          <button disabled={busy} onClick={() => void run(() => reprocessDocument(doc.id))} className={buttonClass}>
            {t('doc.reprocess')}
          </button>
        )}
        <button
          disabled={busy}
          onClick={async () => {
            const ok = await confirm({
              title: t('doc.deleteConfirm', { name: doc.filename }),
              confirmLabel: t('doc.delete'),
              danger: true,
            })
            if (ok) void run(() => deleteDocument(doc.id), () => navigate(KNOWLEDGE_PATH))
          }}
          className={`${buttonClass} text-red-700 dark:text-red-300`}
        >
          {t('doc.delete')}
        </button>
      </div>
      {actionError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {t('doc.actionFailed')} {errorText(actionError.code, actionError.message)}
        </p>
      )}
      {dialog}
      <ManageDocument key={`${doc.id}-${doc.updated_at}`} doc={doc} onChanged={reload} />

      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <h3 className="font-semibold">{t('doc.preview')}</h3>
        {doc.text_preview ? (
          <>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">{t('doc.previewHint')}</p>
            <pre className="mt-3 max-h-96 overflow-y-auto font-sans text-sm whitespace-pre-wrap break-words">{doc.text_preview}</pre>
          </>
        ) : (
          <p className="mt-2 text-sm text-slate-500">{t('doc.previewEmpty')}</p>
        )}
      </section>

      <details className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
        <summary className="cursor-pointer font-semibold">{t('doc.technical')}</summary>
        <dl className="mt-4 grid gap-3 text-sm">
          <Fact label={t('doc.type')}>{doc.mime_type}</Fact>
          <Fact label={t('doc.id')}>
            <code className="text-xs">{doc.id}</code>
          </Fact>
          <Fact label={t('doc.checksum')}>
            <code className="text-xs break-all">{doc.checksum}</code>
          </Fact>
        </dl>
        {/* Keyed by version, so the list reloads after a reprocess. */}
        <ChunkList key={`${doc.id}-${doc.status}-${doc.chunk_count}`} id={doc.id} />
      </details>
    </Page>
  )
}

function ChunkList({ id }: { id: string }) {
  const { t, errorText } = useI18n()
  const [chunks, setChunks] = useState<DocumentChunk[]>([])
  const [total, setTotal] = useState<number | null>(null)
  const [error, setError] = useState<ApiError | null>(null)

  const load = useCallback(
    (offset: number, signal?: AbortSignal) => {
      getDocumentChunks(id, offset, CHUNK_PAGE, signal)
        .then((page) => {
          setChunks((current) => (offset === 0 ? page.items : [...current, ...page.items]))
          setTotal(page.total)
        })
        .catch((err: unknown) => {
          if (signal?.aborted) return
          setError(err instanceof ApiError ? err : new ApiError('unexpected', '', false))
        })
    },
    [id],
  )

  useEffect(() => {
    const controller = new AbortController()
    load(0, controller.signal)
    return () => controller.abort()
  }, [load])

  return (
    <div className="mt-5">
      <h4 className="text-sm font-medium">{t('doc.chunks')}</h4>
      {error && <p className="mt-2 text-sm text-red-700 dark:text-red-300">{errorText(error.code, error.message)}</p>}
      {total === 0 && <p className="mt-2 text-sm text-slate-500">{t('doc.chunksEmpty')}</p>}
      <ol className="mt-3 flex flex-col gap-3">
        {chunks.map((chunk) => (
          <li key={chunk.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-800">
            <p className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
              <span className="font-medium text-slate-700 dark:text-slate-300">
                {t('doc.chunk.title', { n: chunk.index + 1 })}
              </span>
              {chunk.page_start !== null && (
                <span>
                  {chunk.page_start === chunk.page_end
                    ? t('doc.chunk.page', { page: chunk.page_start })
                    : t('doc.chunk.pages', { from: chunk.page_start, to: chunk.page_end ?? chunk.page_start })}
                </span>
              )}
              {chunk.section_path.length > 0 && <span>{chunk.section_path.join(' › ')}</span>}
              <span>{t('doc.chunk.tokens', { count: chunk.token_count })}</span>
            </p>
            <pre className="mt-2 max-h-60 overflow-y-auto font-sans text-sm whitespace-pre-wrap break-words">{chunk.content}</pre>
          </li>
        ))}
      </ol>
      {total !== null && chunks.length < total && (
        <button
          onClick={() => load(chunks.length)}
          className="mt-3 rounded-xl border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
        >
          {t('doc.chunk.more')}
        </button>
      )}
    </div>
  )
}

function Page({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-4xl flex-col gap-5 px-4 py-6">{children}</div>
    </div>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
      <dd className="mt-0.5">{children}</dd>
    </div>
  )
}
