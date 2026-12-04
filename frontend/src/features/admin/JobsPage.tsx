import {
  cancelDocument,
  cancelQueuedJobs,
  getJobs,
  pauseProcessing,
  reindexDocument,
  resumeProcessing,
  retryDocument,
  retryFailedJobs,
} from '../../api/client'
import type { Job, JobsOverview } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { en, type MessageKey } from '../../i18n/messages'
import { KNOWLEDGE_PATH } from '../documents/KnowledgeBasePage'
import { AdminPage, Button, Card, Empty, ErrorNote, Loading, Notice, ProgressBar } from './ui'
import { useAction, useLoad } from './hooks'
import { useConfirm } from './useConfirm'

const POLL_MS = 2000

export function JobsPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const { t } = useI18n()
  const jobs = useLoad(getJobs, POLL_MS)
  const action = useAction()
  const { confirm, dialog } = useConfirm()
  const data = jobs.data

  const act = async (key: string, run: () => Promise<unknown>) => {
    if (await action.run(key, run)) jobs.refresh()
  }

  const failed = data ? (data.extraction.failed ?? 0) + (data.indexing.failed ?? 0) : 0
  const queued = data?.extraction.queued ?? 0

  return (
    <AdminPage
      title={t('jobs.title')}
      intro={t('jobs.intro')}
      actions={
        data && (
          <>
            {data.paused ? (
              <Button tone="primary" busy={action.busy === 'resume'} onClick={() => void act('resume', resumeProcessing)}>
                {t('jobs.resume')}
              </Button>
            ) : (
              <Button busy={action.busy === 'pause'} onClick={() => void act('pause', pauseProcessing)}>
                {t('jobs.pause')}
              </Button>
            )}
            <Button disabled={failed === 0} busy={action.busy === 'retry'} onClick={() => void act('retry', retryFailedJobs)}>
              {t('jobs.retryFailed')}
            </Button>
            <Button
              tone="danger"
              disabled={queued === 0}
              busy={action.busy === 'cancel'}
              onClick={async () => {
                const ok = await confirm({
                  title: t('jobs.cancelTitle', { count: queued }),
                  body: t('jobs.cancelBody'),
                  confirmLabel: t('jobs.cancelQueued'),
                  danger: true,
                })
                if (ok) await act('cancel', cancelQueuedJobs)
              }}
            >
              {t('jobs.cancelQueued')}
            </Button>
          </>
        )
      }
    >
      {dialog}
      {action.error !== null && <ErrorNote error={action.error} />}
      {jobs.error !== null && <ErrorNote error={jobs.error} onRetry={jobs.refresh} />}
      {!data ? (
        jobs.error === null && <Loading />
      ) : (
        <>
          {data.paused && <Notice tone="warning">{t('jobs.pausedNotice')}</Notice>}
          <Summary data={data} />
          {data.jobs.length === 0 ? (
            <Card>
              <Empty>{t('jobs.empty')}</Empty>
            </Card>
          ) : (
            <ul className="flex flex-col gap-2">
              {data.jobs.map((job) => (
                <JobRow
                  key={`${job.stage}-${job.document_id}`}
                  job={job}
                  busy={action.busy}
                  onOpen={() => onNavigate(`${KNOWLEDGE_PATH}/${job.document_id}`)}
                  onRetry={() =>
                    void act(`retry-${job.document_id}`, () =>
                      job.stage === 'extraction' ? retryDocument(job.document_id) : reindexDocument(job.document_id),
                    )
                  }
                  onCancel={() => void act(`cancel-${job.document_id}`, () => cancelDocument(job.document_id))}
                />
              ))}
            </ul>
          )}
        </>
      )}
    </AdminPage>
  )
}

function Summary({ data }: { data: JobsOverview }) {
  const { t } = useI18n()
  const percent = data.processed_documents ? (data.indexed_documents / data.processed_documents) * 100 : 100
  const rows: [string, JobsOverview['extraction']][] = [
    [t('jobs.stage.extraction'), data.extraction],
    [t('jobs.stage.indexing'), data.indexing],
  ]
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {rows.map(([label, counts]) => (
        <Card key={label} title={label}>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-3">
            {(['running', 'queued', 'failed', 'cancelled', 'waiting_for_model'] as const)
              .filter((status) => counts[status])
              .map((status) => (
                <div key={status}>
                  <dt className="text-xs text-slate-500">{t(`jobs.status.${status}`)}</dt>
                  <dd className="text-lg font-semibold tabular-nums">{counts[status]}</dd>
                </div>
              ))}
            {Object.values(counts).every((n) => !n) && <p className="col-span-3 text-slate-500">{t('jobs.nothing')}</p>}
          </dl>
        </Card>
      ))}
      <div className="flex flex-col gap-2 md:col-span-2">
        <ProgressBar value={percent} label={t('jobs.searchReady')} />
        <p className="text-sm text-slate-600 dark:text-slate-300">
          {t('dashboard.indexingProgress', { indexed: data.indexed_documents, total: data.processed_documents })}
        </p>
      </div>
    </div>
  )
}

function JobRow({
  job,
  busy,
  onOpen,
  onRetry,
  onCancel,
}: {
  job: Job
  busy: string | null
  onOpen: () => void
  onRetry: () => void
  onCancel: () => void
}) {
  const { t, errorText } = useI18n()
  const hintKey = job.error_code ? (`jobs.hint.${job.error_code}` as MessageKey) : null
  const tone =
    job.status === 'failed'
      ? 'text-red-700 dark:text-red-400'
      : job.status === 'running'
        ? 'text-sky-700 dark:text-sky-300'
        : 'text-slate-500'
  return (
    <li className="rounded-xl border border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center gap-3">
        <button onClick={onOpen} className="min-w-0 flex-1 truncate text-left text-sm font-medium hover:underline" title={job.filename}>
          {job.filename}
        </button>
        <span className="text-xs text-slate-500">{t(`jobs.stage.${job.stage}`)}</span>
        <span className={`text-xs font-medium ${tone}`}>
          {job.status === 'running' && job.progress !== null
            ? t('jobs.runningProgress', { progress: Math.floor(job.progress) })
            : t(`jobs.status.${job.status}`)}
        </span>
        {(job.status === 'failed' || job.status === 'cancelled') && (
          <Button small busy={busy === `retry-${job.document_id}`} onClick={onRetry}>
            {t('jobs.retry')}
          </Button>
        )}
        {job.stage === 'extraction' && (job.status === 'queued' || job.status === 'running') && (
          <Button small tone="danger" busy={busy === `cancel-${job.document_id}`} onClick={onCancel}>
            {t('jobs.cancel')}
          </Button>
        )}
      </div>
      {job.status === 'failed' && (
        <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
          {job.error_code ? errorText(job.error_code, job.error_message ?? '') : job.error_message}
          {hintKey && hintKey in en && <span className="block text-slate-500">{t(hintKey)}</span>}
        </p>
      )}
    </li>
  )
}
