import { useEffect, useRef, useState } from 'react'
import {
  backupDownloadUrl,
  createBackup,
  deleteBackup,
  getBackupOperation,
  listBackups,
  restoreBackup,
  uploadBackup,
  verifyBackup,
} from '../../api/client'
import type { BackupInfo, BackupOperation } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { en, type MessageKey } from '../../i18n/messages'
import type { Translate } from '../../i18n/translate'
import { formatDate } from '../documents/format'
import { AdminPage, Button, Card, Empty, ErrorNote, Loading, Notice, ProgressBar } from './ui'
import { formatBytes } from './format'
import { useAction, useLoad } from './hooks'
import { useConfirm } from './useConfirm'

const OPERATION_POLL_MS = 1000

export function BackupPage() {
  const { t, locale } = useI18n()
  const backups = useLoad(listBackups)
  const action = useAction()
  const { confirm, dialog } = useConfirm()
  const [operation, setOperation] = useState<BackupOperation | null>(null)
  const [includeConversations, setIncludeConversations] = useState(true)
  const [verified, setVerified] = useState<Record<string, string>>({})
  const [upload, setUpload] = useState<number | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const current = operation ?? backups.data?.operation ?? null
  const running = current?.state === 'running'
  const { refresh } = backups

  // Follow a running operation; the list is reloaded when it ends.
  useEffect(() => {
    if (!running) return
    const timer = setInterval(() => {
      getBackupOperation()
        .then((status) => {
          setOperation(status)
          if (status.state !== 'running') refresh()
        })
        .catch(() => {
          // Briefly unreachable while the data is replaced; keep polling.
        })
    }, OPERATION_POLL_MS)
    return () => clearInterval(timer)
  }, [running, refresh])

  const restore = async (b: BackupInfo) => {
    const word = t('backup.restoreWord')
    const ok = await confirm({
      title: t('backup.restoreTitle'),
      body: (
        <div className="flex flex-col gap-2">
          <p>{t('backup.restoreBody', { date: b.created_at ? formatDate(b.created_at, locale) : b.name })}</p>
          <p>{t('backup.restoreSafety')}</p>
          {b.includes_conversations === false && (
            <p className="font-medium text-amber-700 dark:text-amber-300">{t('backup.restoreNoConversations')}</p>
          )}
        </div>
      ),
      confirmLabel: t('backup.restore'),
      danger: true,
      typeToConfirm: word,
    })
    if (ok) await action.run(`restore-${b.name}`, async () => setOperation(await restoreBackup(b.name)))
  }

  const remove = async (b: BackupInfo) => {
    const ok = await confirm({
      title: t('backup.deleteTitle'),
      body: t('backup.deleteBody', { name: b.name }),
      confirmLabel: t('backup.delete'),
      danger: true,
    })
    if (ok && (await action.run(`delete-${b.name}`, () => deleteBackup(b.name)))) refresh()
  }

  const onUpload = async (file: File) => {
    setUpload(0)
    await action.run('upload', () => uploadBackup(file, setUpload))
    setUpload(null)
    refresh()
  }

  // A finished restore is shown full-screen only if it was followed on this page (after the
  // reload the server still reports it, as a notice).
  const followedRestore = operation?.kind === 'restore' && operation.state === 'succeeded'
  if (current?.kind === 'restore' && (current.state === 'running' || followedRestore)) {
    return <RestoreScreen operation={current} />
  }

  return (
    <AdminPage title={t('backup.title')} intro={t('backup.intro')}>
      {dialog}
      {action.error !== null && <ErrorNote error={action.error} />}
      {current && <OperationNote operation={current} />}
      <Card title={t('backup.create')}>
        <div className="flex flex-col gap-3 text-sm">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={includeConversations}
              onChange={(e) => setIncludeConversations(e.target.checked)}
            />
            {t('backup.includeConversations')}
          </label>
          {backups.data && (
            <p className="text-slate-500 dark:text-slate-400">
              {t('backup.estimate', {
                size: formatBytes(backups.data.estimated_backup_bytes, locale),
                free: formatBytes(backups.data.disk_free_bytes, locale),
              })}
            </p>
          )}
          <p className="text-xs text-slate-500 dark:text-slate-400">{t('backup.contents')}</p>
          <div>
            <Button
              tone="primary"
              disabled={running}
              busy={action.busy === 'create'}
              onClick={() =>
                void action.run('create', async () => setOperation(await createBackup(includeConversations)))
              }
            >
              {t('backup.createButton')}
            </Button>
          </div>
        </div>
      </Card>
      <Notice tone="warning">{t('backup.security')}</Notice>
      <Card
        title={t('backup.list')}
        actions={
          <>
            <input
              ref={fileInput}
              type="file"
              accept=".zip,application/zip"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0]
                e.target.value = ''
                if (file) void onUpload(file)
              }}
            />
            <Button small disabled={running || upload !== null} onClick={() => fileInput.current?.click()}>
              {t('backup.upload')}
            </Button>
          </>
        }
      >
        {upload !== null && (
          <div className="mb-3 flex flex-col gap-1">
            <ProgressBar value={upload * 100} label={t('backup.uploading')} />
            <span className="text-xs text-slate-500">{t('backup.uploading')}</span>
          </div>
        )}
        {backups.error !== null && <ErrorNote error={backups.error} onRetry={refresh} />}
        {!backups.data ? (
          backups.error === null && <Loading />
        ) : backups.data.items.length === 0 ? (
          <Empty>{t('backup.empty')}</Empty>
        ) : (
          <ul className="flex flex-col divide-y divide-slate-100 dark:divide-slate-800">
            {backups.data.items.map((b) => (
              <li key={b.name} className="flex flex-col gap-2 py-3">
                <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  <span className="font-medium">
                    {b.created_at ? formatDate(b.created_at, locale) : b.name}
                  </span>
                  <span className="text-xs text-slate-500">{formatBytes(b.size_bytes, locale)}</span>
                  {b.documents !== null && (
                    <span className="text-xs text-slate-500">{t('backup.documents', { count: b.documents })}</span>
                  )}
                  {b.includes_conversations === false && (
                    <span className="text-xs text-slate-500">{t('backup.noConversations')}</span>
                  )}
                  {b.name.startsWith('before-restore-') && (
                    <span className="text-xs text-slate-500">{t('backup.automatic')}</span>
                  )}
                  <span className="min-w-0 flex-1 truncate text-right font-mono text-xs text-slate-400" title={b.name}>
                    {b.name}
                  </span>
                </div>
                {b.error_code && (
                  <p className="text-xs text-red-700 dark:text-red-400">{known(`backup.error.${b.error_code}`, t) ?? b.error_message}</p>
                )}
                {verified[b.name] && <p className="text-xs text-emerald-700 dark:text-emerald-400">{verified[b.name]}</p>}
                <div className="flex flex-wrap gap-2">
                  <a
                    href={backupDownloadUrl(b.name)}
                    download
                    className="rounded-xl border border-slate-300 px-2.5 py-1 text-xs font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                  >
                    {t('backup.download')}
                  </a>
                  <Button
                    small
                    disabled={running || b.error_code !== null}
                    busy={action.busy === `verify-${b.name}`}
                    onClick={() =>
                      void action.run(`verify-${b.name}`, async () => {
                        const result = await verifyBackup(b.name)
                        setVerified((v) => ({ ...v, [b.name]: t('backup.verified', { files: result.files }) }))
                      })
                    }
                  >
                    {t('backup.verify')}
                  </Button>
                  <Button
                    small
                    tone="danger"
                    disabled={running || b.error_code !== null}
                    busy={action.busy === `restore-${b.name}`}
                    onClick={() => void restore(b)}
                  >
                    {t('backup.restore')}
                  </Button>
                  <Button
                    small
                    tone="danger"
                    disabled={running && current?.backup_name === b.name}
                    busy={action.busy === `delete-${b.name}`}
                    onClick={() => void remove(b)}
                  >
                    {t('backup.delete')}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </AdminPage>
  )
}

function OperationNote({ operation }: { operation: BackupOperation }) {
  const { t, errorText } = useI18n()
  if (operation.state === 'running') {
    return (
      <Card>
        <div className="flex flex-col gap-2 text-sm">
          <p className="font-medium">{known(`backup.stage.${operation.stage}`, t) ?? t('backup.inProgress')}</p>
          <ProgressBar value={operation.progress ?? 0} label={t('backup.inProgress')} />
        </div>
      </Card>
    )
  }
  if (operation.state === 'failed') {
    return (
      <Notice tone="warning">
        {t(operation.kind === 'restore' ? 'backup.restoreFailed' : 'backup.createFailed')}{' '}
        {errorText(operation.error_code ?? 'unexpected', operation.error_message ?? '')}
      </Notice>
    )
  }
  if (operation.state === 'succeeded') {
    return <Notice tone="success">{t(operation.kind === 'restore' ? 'backup.restored' : 'backup.created')}</Notice>
  }
  return null
}

/** Shown while a restore runs: the rest of the application is unavailable until it ends. */
function RestoreScreen({ operation }: { operation: BackupOperation }) {
  const { t } = useI18n()
  const done = operation.state === 'succeeded'
  return (
    <div className="flex min-h-full items-center justify-center p-6">
      <div className="flex w-full max-w-md flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-6 text-center dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-lg font-semibold">{done ? t('backup.restored') : t('backup.restoring')}</h2>
        {done ? (
          <>
            <p className="text-sm text-slate-600 dark:text-slate-300">{t('backup.restoredBody')}</p>
            <div>
              <Button tone="primary" onClick={() => window.location.reload()}>
                {t('backup.reload')}
              </Button>
            </div>
          </>
        ) : (
          <>
            <p className="text-sm text-slate-600 dark:text-slate-300">{known(`backup.stage.${operation.stage}`, t) ?? t('backup.restoring')}</p>
            <ProgressBar value={operation.progress ?? 0} label={t('backup.restoring')} />
            <p className="text-xs text-slate-500">{t('backup.restoringHint')}</p>
          </>
        )}
      </div>
    </div>
  )
}

/** The text for a key built from a server value, or null if the interface has none. */
function known(key: string, t: Translate): string | null {
  return key in en ? t(key as MessageKey) : null
}
