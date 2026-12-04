import { getAdminOverview } from '../../api/client'
import type { AdminOverview, HealthIssue } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { modelStateLabel } from '../knowledge/format'
import { ADMIN_PATHS } from './paths'
import { HEALTH_KEYS, HEALTH_STYLE, issuePath, issueText, SEVERITY_DOT } from './health'
import { AdminPage, Card, ErrorNote, Loading, ProgressBar } from './ui'
import { formatBytes } from './format'
import { useLoad } from './hooks'

const POLL_MS = 5000

export function DashboardPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const { t } = useI18n()
  const overview = useLoad(getAdminOverview, POLL_MS)
  return (
    <AdminPage title={t('dashboard.title')} intro={t('dashboard.intro')}>
      {overview.error !== null && <ErrorNote error={overview.error} onRetry={overview.refresh} />}
      {!overview.data ? (
        overview.error === null && <Loading />
      ) : (
        <Overview data={overview.data} onNavigate={onNavigate} />
      )}
    </AdminPage>
  )
}

function Overview({ data, onNavigate }: { data: AdminOverview; onNavigate: (path: string) => void }) {
  const { t, locale } = useI18n()
  const { documents, jobs, knowledge, runtime } = data
  const pending = documents.uploaded + documents.processing
  const indexedPercent = jobs.processed_documents ? (jobs.indexed_documents / jobs.processed_documents) * 100 : 100
  const tiles: [string, string, string, string][] = [
    [t('dashboard.documents'), String(documents.total), '', ADMIN_PATHS.documents],
    [t('dashboard.ready'), String(jobs.indexed_documents), 'text-emerald-700 dark:text-emerald-400', ADMIN_PATHS.documents],
    [t('dashboard.pending'), String(pending + (jobs.indexing.queued ?? 0)), 'text-sky-700 dark:text-sky-400', ADMIN_PATHS.jobs],
    [
      t('dashboard.failed'),
      String((jobs.extraction.failed ?? 0) + (jobs.indexing.failed ?? 0)),
      (jobs.extraction.failed ?? 0) + (jobs.indexing.failed ?? 0) ? 'text-red-700 dark:text-red-400' : '',
      ADMIN_PATHS.jobs,
    ],
    [t('dashboard.disabled'), String(documents.disabled), '', ADMIN_PATHS.documents],
    [t('dashboard.collections'), String(data.collections), '', ADMIN_PATHS.collections],
    [t('dashboard.assistants'), String(data.assistants), '', ADMIN_PATHS.assistants],
    [t('dashboard.storage'), formatBytes(data.storage_bytes, locale), '', ADMIN_PATHS.health],
  ]
  return (
    <>
      <HealthBanner health={data.health} issues={data.issues} onNavigate={onNavigate} />
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {tiles.map(([label, value, color, target]) => (
          <a
            key={label}
            href={target}
            onClick={(e) => {
              e.preventDefault()
              onNavigate(target)
            }}
            className="rounded-xl border border-slate-200 bg-white px-4 py-3 hover:border-indigo-300 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-indigo-700"
          >
            <dt className="text-xs text-slate-500 dark:text-slate-400">{label}</dt>
            <dd className={`text-2xl font-semibold tabular-nums ${color}`}>{value}</dd>
          </a>
        ))}
      </dl>
      <div className="grid gap-4 md:grid-cols-2">
        <Card title={t('dashboard.indexing')}>
          <div className="flex flex-col gap-2 text-sm">
            <ProgressBar value={indexedPercent} label={t('dashboard.indexing')} />
            <p className="text-slate-600 dark:text-slate-300">
              {t('dashboard.indexingProgress', {
                indexed: jobs.indexed_documents,
                total: jobs.processed_documents,
              })}
            </p>
            {knowledge.rebuild && (
              <p className="text-slate-500">
                {t('dashboard.rebuilding', {
                  done: knowledge.rebuild.indexed_chunks,
                  total: knowledge.rebuild.total_chunks,
                })}
              </p>
            )}
            {jobs.paused && <p className="font-medium text-amber-700 dark:text-amber-300">{t('dashboard.paused')}</p>}
          </div>
        </Card>
        <Card title={t('dashboard.models')}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
            <dt className="text-slate-500">{t('dashboard.runtime')}</dt>
            <dd className={runtime.available ? '' : 'text-red-700 dark:text-red-400'}>
              {runtime.available ? t('dashboard.runtimeOk', { version: runtime.version ?? '' }) : t('dashboard.runtimeDown')}
            </dd>
            <dt className="text-slate-500">{t('dashboard.chatModel')}</dt>
            <dd className={runtime.chat_model_status === 'not_installed' ? 'text-red-700 dark:text-red-400' : ''}>
              {runtime.chat_model} · {t(`dashboard.chatModel.${runtime.chat_model_status}`)}
            </dd>
            <dt className="text-slate-500">{t('dashboard.searchModel')}</dt>
            <dd className={knowledge.model.state === 'ready' ? '' : 'text-amber-700 dark:text-amber-300'}>
              {knowledge.model.name} · {modelStateLabel(knowledge.model.state, t)}
            </dd>
          </dl>
        </Card>
      </div>
    </>
  )
}

export function HealthBanner({
  health,
  issues,
  onNavigate,
}: {
  health: AdminOverview['health']
  issues: HealthIssue[]
  onNavigate: (path: string) => void
}) {
  const { t } = useI18n()
  const shown = issues.filter((i) => i.severity !== 'info' || health === 'good')
  return (
    <section className={`rounded-2xl border px-5 py-4 ${HEALTH_STYLE[health]}`} aria-live="polite">
      <p className="font-semibold">{t(HEALTH_KEYS[health])}</p>
      {shown.length > 0 && (
        <ul className="mt-2 flex flex-col gap-1.5 text-sm">
          {shown.map((issue) => (
            <li key={issue.code} className="flex flex-wrap items-center gap-2">
              <span className={`h-2 w-2 shrink-0 rounded-full ${SEVERITY_DOT[issue.severity]}`} aria-hidden />
              <span className="min-w-0 flex-1">{issueText(issue, t)}</span>
              <a
                href={issuePath(issue)}
                onClick={(e) => {
                  e.preventDefault()
                  onNavigate(issuePath(issue))
                }}
                className="font-medium underline underline-offset-2"
              >
                {t('health.fix')}
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
