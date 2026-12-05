import { useState, type ReactNode } from 'react'
import { getDiagnostics, repairSystem, runSystemChecks } from '../../api/client'
import type { Diagnostics, RepairAction } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { modelStateLabel } from '../knowledge/format'
import { HealthBanner } from './DashboardPage'
import { UpdatesCard } from './UpdatesCard'
import { AdminPage, Button, Card, ErrorNote, Loading, Notice } from './ui'
import { formatBytes } from './format'
import { useAction, useLoad } from './hooks'
import { useConfirm } from './useConfirm'

const POLL_MS = 15_000

export function HealthPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const { t, locale } = useI18n()
  const diagnostics = useLoad(getDiagnostics, POLL_MS)
  const action = useAction()
  const { confirm, dialog } = useConfirm()
  const [result, setResult] = useState<string | null>(null)
  const data = diagnostics.data

  const repair = async (repairAction: RepairAction) => {
    const ok = await confirm({
      title: t(`health.repair.${repairAction}`),
      body: t(`health.repair.${repairAction}.body`),
      confirmLabel: t('health.repair.run'),
    })
    if (!ok) return
    setResult(null)
    await action.run(repairAction, async () => {
      const done = await repairSystem(repairAction)
      setResult(
        repairAction === 'compact_database'
          ? t('health.repair.compacted', { size: formatBytes(done.count, locale) })
          : t('health.repair.done', { count: done.count }),
      )
      diagnostics.refresh()
    })
  }

  return (
    <AdminPage
      title={t('health.title')}
      intro={t('health.intro')}
      actions={
        <>
          <Button onClick={diagnostics.refresh}>{t('health.refresh')}</Button>
          <Button
            busy={action.busy === 'check'}
            onClick={() =>
              void action.run('check', async () => {
                setResult(null)
                diagnostics.setData(await runSystemChecks())
              })
            }
          >
            {t('health.check')}
          </Button>
        </>
      }
    >
      {dialog}
      {action.error !== null && <ErrorNote error={action.error} />}
      {result && <Notice tone="success">{result}</Notice>}
      {diagnostics.error !== null && <ErrorNote error={diagnostics.error} onRetry={diagnostics.refresh} />}
      {!data ? (
        diagnostics.error === null && <Loading />
      ) : (
        <>
          <HealthBanner health={data.health} issues={data.issues} onNavigate={onNavigate} />
          <div className="grid gap-4 md:grid-cols-2">
            <Runtime data={data} />
            <Resources data={data} />
            <Storage data={data} busy={action.busy} onRepair={(a) => void repair(a)} />
            <Indexes data={data} busy={action.busy} onRepair={(a) => void repair(a)} />
          </div>
          <UpdatesCard />
          <Advanced data={data} />
        </>
      )}
    </AdminPage>
  )
}

function Row({ label, children, warn = false }: { label: string; children: ReactNode; warn?: boolean }) {
  return (
    <>
      <dt className="text-slate-500">{label}</dt>
      <dd className={warn ? 'text-red-700 dark:text-red-400' : ''}>{children}</dd>
    </>
  )
}

function Runtime({ data }: { data: Diagnostics }) {
  const { t, locale } = useI18n()
  const { runtime, knowledge } = data
  return (
    <Card title={t('health.runtime')}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
        <Row label={t('dashboard.runtime')} warn={!runtime.available}>
          {runtime.available ? t('dashboard.runtimeOk', { version: runtime.version ?? '' }) : t('dashboard.runtimeDown')}
        </Row>
        <Row label={t('dashboard.chatModel')} warn={runtime.chat_model_status === 'not_installed'}>
          {runtime.chat_model} · {t(`dashboard.chatModel.${runtime.chat_model_status}`)}
        </Row>
        <Row label={t('dashboard.searchModel')} warn={knowledge.model.state !== 'ready'}>
          {knowledge.model.name} · {modelStateLabel(knowledge.model.state, t)}
        </Row>
      </dl>
      {!runtime.available && <p className="mt-3 text-sm text-slate-600 dark:text-slate-300">{t('health.runtimeHelp')}</p>}
      {runtime.chat_model_status === 'not_installed' && (
        <p className="mt-3 text-sm text-slate-600 dark:text-slate-300">
          {t('health.chatModelHelp', { model: runtime.chat_model })}
        </p>
      )}
      {runtime.installed_models.length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer text-slate-600 dark:text-slate-300">
            {t('health.installedModels', { count: runtime.installed_models.length })}
          </summary>
          <ul className="mt-2 flex flex-col gap-1">
            {runtime.installed_models.map((m) => (
              <li key={m.id} className="flex gap-2">
                <span className="min-w-0 flex-1 truncate font-mono text-xs">{m.id}</span>
                <span className="text-xs text-slate-500">
                  {[m.parameter_size, m.quantization, formatBytes(m.size_bytes, locale)].filter(Boolean).join(' · ')}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </Card>
  )
}

function Resources({ data }: { data: Diagnostics }) {
  const { t, locale } = useI18n()
  const r = data.resources
  const lowDisk = r.disk_free_bytes !== null && r.disk_free_bytes < 5 * 1024 ** 3
  return (
    <Card title={t('health.resources')}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
        <Row label={t('health.cpu')}>
          {r.cpu_percent === null ? '—' : t('health.cpuValue', { percent: Math.round(r.cpu_percent), cores: r.cpu_count ?? '—' })}
        </Row>
        <Row label={t('health.memory')}>
          {r.memory_total_bytes === null
            ? '—'
            : t('health.freeOf', {
                free: formatBytes(r.memory_available_bytes, locale),
                total: formatBytes(r.memory_total_bytes, locale),
              })}
        </Row>
        <Row label={t('health.disk')} warn={lowDisk}>
          {r.disk_total_bytes === null
            ? '—'
            : t('health.freeOf', {
                free: formatBytes(r.disk_free_bytes, locale),
                total: formatBytes(r.disk_total_bytes, locale),
              })}
        </Row>
        <Row label={t('health.system')}>{r.platform}</Row>
      </dl>
    </Card>
  )
}

function Storage({
  data,
  busy,
  onRepair,
}: {
  data: Diagnostics
  busy: string | null
  onRepair: (action: RepairAction) => void
}) {
  const { t, locale } = useI18n()
  return (
    <Card title={t('health.storage')}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
        <Row label={t('health.storage.documents')}>{formatBytes(data.documents_bytes, locale)}</Row>
        <Row label={t('health.storage.database')}>{formatBytes(data.database.database_bytes, locale)}</Row>
        <Row label={t('health.storage.backups')}>{formatBytes(data.backups_bytes, locale)}</Row>
        {data.database.reclaimable_bytes > 0 && (
          <Row label={t('health.storage.reclaimable')}>{formatBytes(data.database.reclaimable_bytes, locale)}</Row>
        )}
      </dl>
      {data.database.reclaimable_bytes > 0 && (
        <div className="mt-4">
          <Button small busy={busy === 'compact_database'} onClick={() => onRepair('compact_database')}>
            {t('health.repair.compact_database')}
          </Button>
        </div>
      )}
    </Card>
  )
}

function Indexes({
  data,
  busy,
  onRepair,
}: {
  data: Diagnostics
  busy: string | null
  onRepair: (action: RepairAction) => void
}) {
  const { t } = useI18n()
  const db = data.database
  const vectorMismatch = db.vector_rows !== null && db.vector_rows !== db.active_index_embeddings
  const keywordGap = db.keyword_missing + db.keyword_extra
  return (
    <Card title={t('health.indexes')}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
        <Row label={t('health.integrity')} warn={db.integrity !== null && db.integrity[0] !== 'ok'}>
          {db.integrity === null
            ? t('health.integrity.notChecked')
            : db.integrity[0] === 'ok'
              ? t('health.integrity.ok')
              : t('health.integrity.damaged')}
        </Row>
        <Row label={t('health.keywordIndex')} warn={keywordGap > 0}>
          {keywordGap ? t('health.index.gaps', { count: keywordGap }) : t('health.index.ok')}
        </Row>
        <Row label={t('health.vectorIndex')} warn={vectorMismatch || !db.vector_search_available}>
          {!db.vector_search_available
            ? t('health.vector.unavailable')
            : db.vector_rows === null
              ? t('health.vector.none')
              : vectorMismatch
                ? t('health.index.gaps', { count: Math.abs((db.active_index_embeddings ?? 0) - db.vector_rows) })
                : t('health.index.ok')}
        </Row>
        <Row label={t('health.files')} warn={db.documents_without_file.length > 0}>
          {db.documents_without_file.length
            ? t('health.files.missing', { count: db.documents_without_file.length })
            : t('health.index.ok')}
        </Row>
      </dl>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button small busy={busy === 'rebuild_keyword_index'} onClick={() => onRepair('rebuild_keyword_index')}>
          {t('health.repair.rebuild_keyword_index')}
        </Button>
        <Button
          small
          disabled={db.vector_rows === null}
          busy={busy === 'rebuild_vector_index'}
          onClick={() => onRepair('rebuild_vector_index')}
        >
          {t('health.repair.rebuild_vector_index')}
        </Button>
        <Button
          small
          disabled={db.leftover_folders === 0}
          busy={busy === 'remove_leftover_files'}
          onClick={() => onRepair('remove_leftover_files')}
        >
          {t('health.repair.remove_leftover_files')}
        </Button>
      </div>
      {db.documents_without_file.length > 0 && (
        <p className="mt-3 text-xs text-slate-600 dark:text-slate-300">{t('health.files.help')}</p>
      )}
    </Card>
  )
}

function Advanced({ data }: { data: Diagnostics }) {
  const { t } = useI18n()
  const db = data.database
  const rows: [string, string][] = [
    [t('health.adv.version'), data.version],
    [t('health.adv.python'), data.python_version],
    [t('health.adv.schema'), String(db.schema_version)],
    [t('health.adv.dataDir'), data.data_dir],
    [t('health.adv.documentsDir'), data.documents_dir],
    [t('health.adv.embeddings'), `${db.active_index_embeddings ?? '—'} / ${db.vector_rows ?? '—'}`],
    [t('health.adv.keyword'), `${db.keyword_missing} / ${db.keyword_extra}`],
    [t('health.adv.leftovers'), String(db.leftover_folders)],
    [t('health.adv.integrity'), db.integrity ? db.integrity.join('; ') : '—'],
    [t('health.adv.runtimeDetail'), data.runtime.detail ?? '—'],
  ]
  return (
    <details className="rounded-2xl border border-slate-200 bg-white p-5 text-sm dark:border-slate-800 dark:bg-slate-900">
      <summary className="cursor-pointer font-semibold">{t('health.advanced')}</summary>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
        {rows.map(([label, value]) => (
          <Row key={label} label={label}>
            <span className="font-mono text-xs break-all">{value}</span>
          </Row>
        ))}
      </dl>
    </details>
  )
}
