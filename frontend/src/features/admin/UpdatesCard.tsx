import { checkForUpdates, downloadUpdate, getUpdates, installUpdate } from '../../api/client'
import { useI18n } from '../../i18n/context'
import { formatDate } from '../documents/format'
import { formatBytes } from './format'
import { useAction, useLoad } from './hooks'
import { Button, Card, ErrorNote, Notice, ProgressBar } from './ui'
import { useConfirm } from './useConfirm'

/** Check for a newer LocalMind (online, on request), read what changed, install it. */
export function UpdatesCard() {
  const { t, locale, errorText } = useI18n()
  const updates = useLoad(getUpdates, 2000)
  const action = useAction()
  const { confirm, dialog } = useConfirm()
  const data = updates.data
  if (!data) return null
  const release = data.release
  const notes = release ? (release.notes[locale] ?? release.notes.en ?? '') : ''
  const run = (key: string, request: () => Promise<unknown>) =>
    void action.run(key, async () => {
      await request()
      updates.refresh()
    })

  return (
    <Card title={t('updates.title')}>
      {dialog}
      <div className="flex flex-col gap-3 text-sm">
        <p>{t('updates.current', { version: data.current_version })}</p>
        {data.last_result && (
          <Notice tone={data.last_result.result === 'succeeded' ? 'success' : 'warning'}>
            {t(data.last_result.result === 'succeeded' ? 'updates.lastSucceeded' : 'updates.lastRolledBack', {
              from: data.last_result.from_version,
              to: data.last_result.to_version,
            })}
          </Notice>
        )}
        {!data.enabled ? (
          <p className="text-slate-500 dark:text-slate-400">{t('updates.disabled')}</p>
        ) : (
          <>
            {data.checked_at && !data.error_code && !data.available && (
              <Notice tone="success">{t('updates.upToDate')}</Notice>
            )}
            {data.error_code && <Notice tone="warning">{errorText(data.error_code, data.error_message ?? '')}</Notice>}
            {release && data.available && (
              <div className="flex flex-col gap-2 rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                <p className="font-medium">
                  {t('updates.available', { version: release.version })}
                  {release.released_at && (
                    <span className="ml-2 text-xs font-normal text-slate-500">{formatDate(release.released_at, locale)}</span>
                  )}
                </p>
                {notes && <p className="whitespace-pre-wrap text-slate-600 dark:text-slate-300">{notes}</p>}
                {data.download === 'downloading' && (
                  <ProgressBar value={(data.downloaded_bytes / release.size) * 100} label={t('updates.downloading')} />
                )}
                <div className="flex flex-wrap gap-2">
                  {data.download !== 'ready' && (
                    <Button
                      small
                      busy={action.busy === 'download' || data.download === 'downloading'}
                      onClick={() => run('download', downloadUpdate)}
                    >
                      {t('updates.download', { size: formatBytes(release.size, locale) })}
                    </Button>
                  )}
                  {data.download === 'ready' && data.can_install && (
                    <Button
                      small
                      tone="primary"
                      busy={action.busy === 'install'}
                      onClick={async () => {
                        const ok = await confirm({
                          title: t('updates.installTitle', { version: release.version }),
                          body: t('updates.installBody'),
                          confirmLabel: t('updates.install'),
                        })
                        if (ok) run('install', installUpdate)
                      }}
                    >
                      {t('updates.install')}
                    </Button>
                  )}
                </div>
                {data.download === 'ready' && !data.can_install && (
                  <p className="text-xs text-slate-500">{t('updates.installWindowsOnly')}</p>
                )}
              </div>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Button small busy={action.busy === 'check'} onClick={() => run('check', checkForUpdates)}>
                {t('updates.check')}
              </Button>
              <span className="text-xs text-slate-500 dark:text-slate-400">{t('updates.privacy')}</span>
            </div>
          </>
        )}
        {action.error !== null && <ErrorNote error={action.error} />}
      </div>
    </Card>
  )
}
