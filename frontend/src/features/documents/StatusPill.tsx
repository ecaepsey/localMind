import type { DocumentStatus } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { STATUS_KEYS } from './format'

const STYLES: Record<DocumentStatus, string> = {
  uploaded: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
  processing: 'bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-200',
  processed: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200',
  failed: 'bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-200',
}

export function StatusPill({ status }: { status: DocumentStatus }) {
  const { t } = useI18n()
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${STYLES[status]}`}>
      {status === 'processing' && <span className="size-1.5 animate-pulse rounded-full bg-current" aria-hidden />}
      {t(STATUS_KEYS[status])}
    </span>
  )
}
