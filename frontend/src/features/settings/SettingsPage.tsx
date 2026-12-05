import { useEffect, type ReactNode } from 'react'
import { getBusinessProfile, getDesktopInfo, saveBusinessProfile, setAutostart } from '../../api/client'
import type { BusinessProfile } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { useAction, useLoad } from '../admin/hooks'
import { ADMIN_PATHS } from '../admin/paths'
import { ErrorNote } from '../admin/ui'
import { TextField } from './fields'
import { fromProfileDraft, toProfileDraft, validateProfile } from './form'
import { LIMITS } from './limits'
import { useSettingsForm } from './useSettingsForm'

// Module-level so the form hooks get stable references.
const PROFILE_FORM = {
  load: getBusinessProfile,
  save: saveBusinessProfile,
  toDraft: toProfileDraft,
  fromDraft: fromProfileDraft,
  validate: validateProfile,
}

interface Props {
  onDirtyChange: (dirty: boolean) => void
  onNavigate: (path: string) => void
}

/** The business profile, shared by all assistants. Assistants have their own page. */
export function SettingsPage({ onDirtyChange, onNavigate }: Props) {
  const { t } = useI18n()
  const profile = useSettingsForm<BusinessProfile, BusinessProfile>(PROFILE_FORM)
  const dirty = profile.dirty

  useEffect(() => {
    onDirtyChange(dirty)
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty, onDirtyChange])

  useEffect(() => () => onDirtyChange(false), [onDirtyChange])

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-3xl flex-col gap-6 px-4 py-6">
        <div>
          <h2 className="text-xl font-semibold">{t('settings.title')}</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{t('settings.intro')}</p>
        </div>

        <Section
          title={t('settings.profile.title')}
          form={profile}
          fields={(draft, set) => (
            <>
              <TextField
                label={t('settings.profile.companyName')}
                placeholder={t('settings.profile.companyNamePlaceholder')}
                value={draft.company_name}
                max={LIMITS.companyName}
                error={profile.errors.company_name}
                onChange={(v) => set('company_name', v)}
              />
              <TextField
                label={t('settings.profile.industry')}
                placeholder={t('settings.profile.industryPlaceholder')}
                value={draft.industry}
                max={LIMITS.industry}
                error={profile.errors.industry}
                onChange={(v) => set('industry', v)}
              />
              <TextField
                label={t('settings.profile.description')}
                placeholder={t('settings.profile.descriptionPlaceholder')}
                hint={t('settings.profile.descriptionHint')}
                value={draft.description}
                max={LIMITS.description}
                rows={5}
                error={profile.errors.description}
                onChange={(v) => set('description', v)}
              />
              <TextField
                label={t('settings.profile.language')}
                hint={t('settings.profile.languageHint')}
                value={draft.preferred_language}
                max={LIMITS.preferredLanguage}
                error={profile.errors.preferred_language}
                onChange={(v) => set('preferred_language', v)}
              />
            </>
          )}
        />

        <DesktopSection />
        <section className="rounded-2xl border border-slate-200 bg-white p-5 text-sm dark:border-slate-800 dark:bg-slate-900">
          <h3 className="mb-2 font-semibold">{t('settings.assistantsMoved.title')}</h3>
          <p className="text-slate-600 dark:text-slate-300">{t('settings.assistantsMoved.body')}</p>
          <button
            onClick={() => onNavigate(ADMIN_PATHS.assistants)}
            className="mt-3 rounded-xl border border-slate-300 px-3 py-1.5 font-medium hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            {t('settings.assistantsMoved.link')}
          </button>
        </section>
      </div>
    </div>
  )
}

type Form<Draft extends object> = ReturnType<typeof useSettingsForm<unknown, Draft>>

interface SectionProps<Draft extends object> {
  title: string
  form: Form<Draft>
  fields: (draft: Draft, set: Form<Draft>['setField']) => ReactNode
}

function Section<Draft extends object>({ title, form, fields }: SectionProps<Draft>) {
  const { t, errorText } = useI18n()
  const errorMessage = form.error
    ? form.error.code
      ? errorText(form.error.code, form.error.message)
      : t(form.error.fallback)
    : null
  const invalid = Object.keys(form.errors).length > 0
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <h3 className="mb-4 font-semibold">{title}</h3>
      {form.status === 'loading' && <p className="text-sm text-slate-500">{t('settings.loading')}</p>}
      {form.status === 'load-error' && (
        <div role="alert" className="flex items-center gap-3 text-sm text-red-700 dark:text-red-300">
          <span className="flex-1">{errorMessage}</span>
          <button onClick={form.retryLoad} className="font-medium underline underline-offset-2">
            {t('settings.retry')}
          </button>
        </div>
      )}
      {form.draft && (
        <form
          className="flex flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            void form.submit()
          }}
        >
          {fields(form.draft, form.setField)}
          {form.error && form.status !== 'load-error' && (
            <p
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200"
            >
              {errorMessage}
            </p>
          )}
          <div className="flex items-center gap-3">
            <button
              type="submit"
              disabled={!form.dirty || invalid || form.status === 'saving'}
              className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
            >
              {form.status === 'saving' ? t('settings.saving') : t('settings.save')}
            </button>
            {form.dirty && <span className="text-sm text-amber-600 dark:text-amber-400">{t('settings.unsaved')}</span>}
            {!form.dirty && form.justSaved && (
              <span className="text-sm text-emerald-600 dark:text-emerald-400">{t('settings.saved')}</span>
            )}
          </div>
        </form>
      )}
    </section>
  )
}

/** Installed Windows app: start LocalMind when the user signs in. */
function DesktopSection() {
  const { t } = useI18n()
  const desktop = useLoad(getDesktopInfo)
  const action = useAction()
  if (!desktop.data?.autostart_supported) return null
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 text-sm dark:border-slate-800 dark:bg-slate-900">
      <h3 className="mb-3 font-semibold">{t('desktop.title')}</h3>
      <label className="flex items-start gap-3">
        <input
          type="checkbox"
          className="mt-1"
          checked={desktop.data.autostart_enabled}
          disabled={action.busy !== null}
          onChange={(e) =>
            void action.run('autostart', async () => desktop.setData(await setAutostart(e.target.checked)))
          }
        />
        <span className="flex flex-col gap-0.5">
          <span className="font-medium">{t('desktop.autostart')}</span>
          <span className="text-xs text-slate-500 dark:text-slate-400">{t('desktop.autostartHint')}</span>
        </span>
      </label>
      {action.error !== null && <ErrorNote error={action.error} />}
      <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
        {t('desktop.version', { version: desktop.data.version })}
      </p>
    </section>
  )
}
