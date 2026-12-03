import { useEffect, useRef } from 'react'
import { documentFileUrl } from '../../api/client'
import type { CitationInfo, SourceRef } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { navigate } from '../../lib/navigation'

interface Props {
  source: CitationInfo | SourceRef
  onClose: () => void
}

function isCitation(source: CitationInfo | SourceRef): source is CitationInfo {
  return 'availability' in source
}

/** The cited excerpt with its document, page and section, from application-owned metadata. */
export function SourcePreview({ source, onClose }: Props) {
  const { t } = useI18n()
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    dialog.current?.showModal()
  }, [])

  const citation = isCitation(source) ? source : null
  const deleted = citation?.availability === 'deleted'
  const pages =
    source.page_start === null
      ? null
      : source.page_end !== null && source.page_end !== source.page_start
        ? t('source.pages', { from: source.page_start, to: source.page_end })
        : t('source.page', { page: source.page_start })

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      onClick={(e) => e.target === dialog.current && dialog.current?.close()}
      className="m-auto w-[min(40rem,calc(100vw-2rem))] rounded-2xl border border-slate-200 bg-white p-0 text-slate-900 backdrop:bg-black/40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
    >
      <div className="flex flex-col gap-3 p-5">
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-xs text-slate-500">{t('source.title', { n: source.number })}</p>
            <h3 className="font-semibold break-words">{source.document_name}</h3>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              {[pages, source.section_path.join(' › ') || null].filter(Boolean).join(' — ')}
            </p>
          </div>
          <button onClick={() => dialog.current?.close()} className="text-sm text-slate-500 hover:text-slate-800">
            {t('source.close')}
          </button>
        </div>
        {deleted && <p className="text-sm text-amber-700 dark:text-amber-400">{t('source.deleted')}</p>}
        {citation?.availability === 'changed' && (
          <p className="text-sm text-amber-700 dark:text-amber-400">{t('source.changed')}</p>
        )}
        {citation?.excerpt ? (
          <pre className="max-h-80 overflow-y-auto rounded-lg bg-slate-50 p-3 font-sans text-sm whitespace-pre-wrap break-words dark:bg-slate-800">
            {citation.excerpt}
          </pre>
        ) : (
          !deleted && <p className="text-sm text-slate-500">{t('source.noExcerpt')}</p>
        )}
        {!deleted && source.document_id && (
          <div className="flex flex-wrap gap-3 text-sm">
            <a
              href={documentFileUrl(source.document_id, source.page_start)}
              target="_blank"
              rel="noreferrer noopener"
              className="font-medium text-indigo-600 hover:underline dark:text-indigo-400"
            >
              {t('source.open')}
            </a>
            <button
              onClick={() => {
                dialog.current?.close()
                navigate(`/knowledge/${source.document_id}`)
              }}
              className="text-indigo-600 hover:underline dark:text-indigo-400"
            >
              {t('source.openKb')}
            </button>
          </div>
        )}
      </div>
    </dialog>
  )
}
