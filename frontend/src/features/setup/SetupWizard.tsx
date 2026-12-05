import { useCallback, useEffect, useState, type ReactNode } from 'react'
import {
  cancelSetup,
  chooseSetupModel,
  completeSetup,
  getAssistantConfig,
  getBusinessProfile,
  getKnowledgeSettings,
  getSetupStatus,
  prepareSetup,
  saveAssistantConfig,
  saveBusinessProfile,
  saveKnowledgeSettings,
  saveSetupStep,
} from '../../api/client'
import type { BusinessProfile, KnowledgeSettings, SetupStep } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { en, type MessageKey } from '../../i18n/messages'
import { LOCALES, isLocale } from '../../i18n/translate'
import { formatBytes } from '../admin/format'
import { useAction, useLoad } from '../admin/hooks'
import { Button, ErrorNote, Loading, Notice, ProgressBar } from '../admin/ui'
import { DropZone, UploadList } from '../documents/KnowledgeBasePage'
import { useUploads } from '../documents/useUploads'
import { TextField } from '../settings/fields'
import { LIMITS } from '../settings/limits'
import { modelLabel, runtimeText, STEP_ORDER } from './format'

const DEFAULT_MAX_UPLOAD_BYTES = 50 * 1024 * 1024
const POLL_MS = 1000

/** First-launch setup: guides a new installation from hardware check to the first chat. */
export function SetupWizard({ initialStep, onDone }: { initialStep: SetupStep; onDone: () => void }) {
  const { t, locale, setLocale } = useI18n()
  const [step, setStep] = useState<SetupStep>(initialStep)
  const go = (next: SetupStep) => {
    setStep(next)
    void saveSetupStep(next).catch(() => {
      // Saving progress is a convenience; the wizard keeps working without it.
    })
  }
  const index = STEP_ORDER.indexOf(step)

  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-2xl flex-col gap-6 px-4 py-8">
        <div className="flex items-center gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-xs font-medium text-indigo-600 dark:text-indigo-400">
              {t('setup.progress', { step: index + 1, total: STEP_ORDER.length })}
            </p>
            <h2 className="text-xl font-semibold">{t(`setup.title.${step}`)}</h2>
          </div>
          <select
            value={locale}
            onChange={(e) => isLocale(e.target.value) && setLocale(e.target.value)}
            aria-label={t('nav.language')}
            className="rounded-lg border border-slate-300 bg-transparent px-2 py-1.5 text-sm dark:border-slate-700"
          >
            {LOCALES.map((l) => (
              <option key={l} value={l}>
                {l.toUpperCase()}
              </option>
            ))}
          </select>
        </div>
        <ProgressBar value={((index + 1) / STEP_ORDER.length) * 100} label={t('setup.progressLabel')} />
        <section className="flex flex-col gap-5 rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900">
          {step === 'welcome' && <Welcome onNext={() => go('hardware')} onSkip={onDone} />}
          {step === 'hardware' && <Hardware onBack={() => go('welcome')} onNext={() => go('model')} />}
          {step === 'model' && <ModelChoice onBack={() => go('hardware')} onNext={() => go('download')} />}
          {step === 'download' && <Download onBack={() => go('model')} onNext={() => go('business')} />}
          {step === 'business' && <Business onBack={() => go('download')} onNext={() => go('assistant')} />}
          {step === 'assistant' && <Assistant onBack={() => go('business')} onNext={() => go('documents')} />}
          {step === 'documents' && <Documents onBack={() => go('assistant')} onNext={() => go('ready')} />}
          {step === 'ready' && <Ready onBack={() => go('documents')} onDone={onDone} />}
        </section>
      </div>
    </div>
  )
}

function Nav({
  onBack,
  onNext,
  nextLabel,
  nextDisabled = false,
  busy = false,
  extra,
}: {
  onBack?: () => void
  onNext: () => void
  nextLabel?: string
  nextDisabled?: boolean
  busy?: boolean
  extra?: ReactNode
}) {
  const { t } = useI18n()
  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 pt-4 dark:border-slate-800">
      {onBack && <Button onClick={onBack}>{t('setup.back')}</Button>}
      {extra}
      <span className="flex-1" />
      <Button tone="primary" onClick={onNext} disabled={nextDisabled} busy={busy}>
        {nextLabel ?? t('setup.continue')}
      </Button>
    </div>
  )
}

function Welcome({ onNext, onSkip }: { onNext: () => void; onSkip: () => void }) {
  const { t } = useI18n()
  const action = useAction()
  return (
    <>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t('setup.welcome.intro')}</p>
      <ul className="flex list-disc flex-col gap-1.5 pl-5 text-sm text-slate-600 dark:text-slate-300">
        <li>{t('setup.welcome.local')}</li>
        <li>{t('setup.welcome.time')}</li>
        <li>{t('setup.welcome.later')}</li>
      </ul>
      <Nav
        onNext={onNext}
        nextLabel={t('setup.welcome.start')}
        extra={
          <button
            onClick={() => void action.run('skip', async () => {
              await completeSetup()
              onSkip()
            })}
            className="text-xs text-slate-500 underline underline-offset-2"
          >
            {t('setup.welcome.skip')}
          </button>
        }
      />
    </>
  )
}

function Hardware({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const { t, locale } = useI18n()
  const load = useCallback((signal: AbortSignal) => getSetupStatus(signal, true), [])
  const status = useLoad(load)
  if (!status.data) return status.error ? <ErrorNote error={status.error} onRetry={status.refresh} /> : <Loading />
  const h = status.data.hardware
  const rows: [string, string][] = [
    [t('setup.hw.system'), `${h.os} ${h.os_version} (${h.architecture})`],
    [t('setup.hw.memory'), formatBytes(h.memory_total_bytes, locale)],
    [t('setup.hw.cpu'), h.cpu_cores ? t('setup.hw.cores', { count: h.cpu_cores }) : '—'],
    [
      t('setup.hw.gpu'),
      h.gpus.length
        ? h.gpus.map((g) => (g.memory_bytes ? `${g.name} (${formatBytes(g.memory_bytes, locale)})` : g.name)).join(', ')
        : t('setup.hw.noGpu'),
    ],
    [t('setup.hw.disk'), formatBytes(h.disk_free_bytes, locale)],
  ]
  const warnings = status.data.recommendation.warnings
  return (
    <>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t('setup.hw.intro')}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-slate-500">{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {warnings.length === 0 ? (
        <Notice tone="success">{t('setup.hw.ok')}</Notice>
      ) : (
        warnings.map((w) => (
          <Notice key={w} tone="warning">
            {`setup.warning.${w}` in en ? t(`setup.warning.${w}` as MessageKey) : w}
          </Notice>
        ))
      )}
      <Nav onBack={onBack} onNext={onNext} />
    </>
  )
}

function ModelChoice({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const { t, locale } = useI18n()
  const status = useLoad(getSetupStatus)
  const action = useAction()
  const [chosen, setChosen] = useState<string | null>(null)
  if (!status.data) return status.error ? <ErrorNote error={status.error} onRetry={status.refresh} /> : <Loading />
  const { recommendation, hardware } = status.data
  const selected = chosen ?? status.data.chat_model.name
  return (
    <>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t('setup.model.intro')}</p>
      <fieldset className="flex flex-col gap-2">
        {recommendation.options.map((option) => {
          const tooBig = (hardware.memory_total_bytes ?? 0) < option.min_memory_bytes
          return (
            <label
              key={option.name}
              className="flex cursor-pointer gap-3 rounded-xl border border-slate-200 p-3 has-[:checked]:border-indigo-500 dark:border-slate-700"
            >
              <input
                type="radio"
                name="setup-model"
                className="mt-1"
                checked={selected === option.name}
                onChange={() => setChosen(option.name)}
              />
              <span className="flex flex-1 flex-col gap-0.5 text-sm">
                <span className="flex flex-wrap items-center gap-2 font-medium">
                  {modelLabel(option.name, t)}
                  {option.name === recommendation.chat_model && <Badge tone="indigo">{t('setup.model.recommended')}</Badge>}
                  {option.installed && <Badge tone="emerald">{t('setup.model.installed')}</Badge>}
                  {option.experimental && <Badge tone="amber">{t('setup.model.experimental')}</Badge>}
                </span>
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  {t('setup.model.details', {
                    size: option.installed ? t('setup.model.noDownload') : formatBytes(option.size_bytes, locale),
                    memory: formatBytes(option.min_memory_bytes, locale),
                  })}
                </span>
                {tooBig && <span className="text-xs text-amber-700 dark:text-amber-300">{t('setup.model.tooBig')}</span>}
              </span>
            </label>
          )
        })}
      </fieldset>
      <p className="text-xs text-slate-500 dark:text-slate-400">{t('setup.model.searchModel')}</p>
      {action.error !== null && <ErrorNote error={action.error} />}
      <Nav
        onBack={onBack}
        busy={action.busy === 'choose'}
        onNext={async () => {
          if (await action.run('choose', () => chooseSetupModel(selected))) onNext()
        }}
      />
    </>
  )
}

function Badge({ tone, children }: { tone: 'indigo' | 'emerald' | 'amber'; children: ReactNode }) {
  const color = {
    indigo: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200',
    emerald: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200',
    amber: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200',
  }[tone]
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${color}`}>{children}</span>
}

function Download({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const { t, errorText } = useI18n()
  const status = useLoad(getSetupStatus, POLL_MS)
  const action = useAction()
  const [started, setStarted] = useState(false)
  const data = status.data
  const { run } = action

  // Starts (or resumes) automatically when the step opens.
  useEffect(() => {
    if (!data || started) return
    setStarted(true)
    if (!data.ready && !data.preparing) void run('prepare', prepareSetup)
  }, [data, started, run])

  if (!data) return status.error ? <ErrorNote error={status.error} onRetry={status.refresh} /> : <Loading />
  const runtime = data.runtime
  const runtimeProgress =
    runtime.state === 'downloading' && runtime.download_total
      ? (runtime.download_bytes / runtime.download_total) * 100
      : null
  return (
    <>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t('setup.download.intro')}</p>
      <ul className="flex flex-col gap-4">
        <Item
          label={t('setup.download.runtime')}
          done={runtime.reachable}
          text={runtimeText(data, t)}
          progress={runtimeProgress}
        />
        {(['chat_model', 'embedding_model'] as const).map((key) => {
          const model = data[key]
          const downloading = model.download.status === 'downloading'
          return (
            <Item
              key={key}
              label={t(key === 'chat_model' ? 'setup.download.chat' : 'setup.download.search', { name: model.name })}
              done={model.installed}
              text={
                model.installed
                  ? t('setup.download.ready')
                  : downloading
                    ? t('setup.download.downloading')
                    : t('setup.download.waiting')
              }
              progress={downloading ? (model.download.progress ?? 0) : null}
            />
          )
        })}
      </ul>
      {data.error_code && !data.preparing && (
        <Notice tone="warning">{errorText(data.error_code, data.error_message ?? '')}</Notice>
      )}
      {action.error !== null && <ErrorNote error={action.error} />}
      {data.ready ? (
        <Notice tone="success">{t('setup.download.done')}</Notice>
      ) : (
        <p className="text-xs text-slate-500 dark:text-slate-400">{t('setup.download.resumeNote')}</p>
      )}
      <Nav
        onBack={data.preparing ? undefined : onBack}
        onNext={onNext}
        nextDisabled={!data.ready}
        extra={
          data.preparing ? (
            <Button busy={action.busy === 'cancel'} onClick={() => void action.run('cancel', cancelSetup)}>
              {t('setup.download.cancel')}
            </Button>
          ) : (
            !data.ready && (
              <Button busy={action.busy === 'prepare'} onClick={() => void action.run('prepare', prepareSetup)}>
                {t('setup.download.retry')}
              </Button>
            )
          )
        }
      />
    </>
  )
}

function Item({ label, done, text, progress }: { label: string; done: boolean; text: string; progress: number | null }) {
  return (
    <li className="flex flex-col gap-1.5 text-sm">
      <div className="flex items-center gap-2">
        <span
          className={`h-2.5 w-2.5 shrink-0 rounded-full ${done ? 'bg-emerald-500' : progress !== null ? 'bg-sky-500' : 'bg-slate-300'}`}
          aria-hidden
        />
        <span className="font-medium">{label}</span>
        <span className="ml-auto text-xs text-slate-500">{text}</span>
      </div>
      {progress !== null && <ProgressBar value={progress} label={label} />}
    </li>
  )
}

function Business({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const { t } = useI18n()
  const profile = useLoad(getBusinessProfile)
  const action = useAction()
  const [draft, setDraft] = useState<BusinessProfile | null>(null)
  const value = draft ?? profile.data
  if (!value) return profile.error ? <ErrorNote error={profile.error} onRetry={profile.refresh} /> : <Loading />
  const set = (key: keyof BusinessProfile, text: string) => setDraft({ ...value, [key]: text })
  return (
    <>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t('setup.business.intro')}</p>
      <TextField
        label={t('settings.profile.companyName')}
        placeholder={t('settings.profile.companyNamePlaceholder')}
        value={value.company_name}
        max={LIMITS.companyName}
        onChange={(v) => set('company_name', v)}
      />
      <TextField
        label={t('settings.profile.industry')}
        placeholder={t('settings.profile.industryPlaceholder')}
        value={value.industry}
        max={LIMITS.industry}
        onChange={(v) => set('industry', v)}
      />
      <TextField
        label={t('settings.profile.description')}
        placeholder={t('settings.profile.descriptionPlaceholder')}
        value={value.description}
        max={LIMITS.description}
        rows={4}
        onChange={(v) => set('description', v)}
      />
      <TextField
        label={t('settings.profile.language')}
        hint={t('settings.profile.languageHint')}
        value={value.preferred_language}
        max={LIMITS.preferredLanguage}
        onChange={(v) => set('preferred_language', v)}
      />
      {action.error !== null && <ErrorNote error={action.error} />}
      <Nav
        onBack={onBack}
        busy={action.busy === 'save'}
        nextDisabled={
          value.company_name.trim().length > LIMITS.companyName || value.description.trim().length > LIMITS.description
        }
        onNext={async () => {
          const trimmed = Object.fromEntries(Object.entries(value).map(([k, v]) => [k, v.trim()])) as BusinessProfile
          if (await action.run('save', () => saveBusinessProfile(trimmed))) onNext()
        }}
      />
    </>
  )
}

const MODES = ['knowledge_only', 'assisted', 'general'] as const

function Assistant({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const { t } = useI18n()
  const load = useCallback(
    async (signal: AbortSignal) => {
      const [config, knowledge] = await Promise.all([getAssistantConfig(signal), getKnowledgeSettings(signal)])
      return { config, knowledge }
    },
    [],
  )
  const current = useLoad(load)
  const action = useAction()
  const [name, setName] = useState<string | null>(null)
  const [mode, setMode] = useState<KnowledgeSettings['mode'] | null>(null)
  if (!current.data) return current.error ? <ErrorNote error={current.error} onRetry={current.refresh} /> : <Loading />
  const { config, knowledge } = current.data
  const nameValue = name ?? config.name
  const modeValue = mode ?? knowledge.mode
  return (
    <>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t('setup.assistant.intro')}</p>
      <TextField
        label={t('settings.assistant.name')}
        placeholder={t('settings.assistant.namePlaceholder')}
        value={nameValue}
        max={LIMITS.assistantName}
        onChange={setName}
      />
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-2 text-sm font-medium">{t('settings.knowledge.title')}</legend>
        {MODES.map((m) => (
          <label
            key={m}
            className="flex cursor-pointer gap-3 rounded-xl border border-slate-200 p-3 has-[:checked]:border-indigo-500 dark:border-slate-700"
          >
            <input type="radio" name="setup-mode" className="mt-1" checked={modeValue === m} onChange={() => setMode(m)} />
            <span className="flex flex-col gap-0.5">
              <span className="text-sm font-medium">{t(`settings.knowledge.${m}`)}</span>
              <span className="text-xs text-slate-500 dark:text-slate-400">{t(`settings.knowledge.${m}Hint`)}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <p className="text-xs text-slate-500 dark:text-slate-400">{t('setup.assistant.more')}</p>
      {action.error !== null && <ErrorNote error={action.error} />}
      <Nav
        onBack={onBack}
        busy={action.busy === 'save'}
        nextDisabled={nameValue.trim().length > LIMITS.assistantName}
        onNext={async () => {
          const ok = await action.run('save', async () => {
            await saveAssistantConfig({ ...config, name: nameValue.trim() })
            await saveKnowledgeSettings({ ...knowledge, mode: modeValue })
          })
          if (ok) onNext()
        }}
      />
    </>
  )
}

function Documents({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const { t } = useI18n()
  const uploads = useUploads(DEFAULT_MAX_UPLOAD_BYTES, t, () => {})
  const busy = uploads.items.some((i) => i.state === 'queued' || i.state === 'uploading')
  const done = uploads.items.filter((i) => i.state === 'done').length
  return (
    <>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t('setup.documents.intro')}</p>
      <DropZone maxBytes={DEFAULT_MAX_UPLOAD_BYTES} onFiles={uploads.add} />
      {uploads.items.length > 0 && <UploadList items={uploads.items} onClear={uploads.clearFinished} />}
      <p className="text-xs text-slate-500 dark:text-slate-400">{t('setup.documents.later')}</p>
      <Nav
        onBack={onBack}
        onNext={onNext}
        nextDisabled={busy}
        nextLabel={done ? t('setup.continue') : t('setup.documents.skip')}
      />
    </>
  )
}

function Ready({ onBack, onDone }: { onBack: () => void; onDone: () => void }) {
  const { t } = useI18n()
  const action = useAction()
  return (
    <>
      <p className="text-sm text-slate-600 dark:text-slate-300">{t('setup.ready.intro')}</p>
      <ul className="flex list-disc flex-col gap-1.5 pl-5 text-sm text-slate-600 dark:text-slate-300">
        <li>{t('setup.ready.chat')}</li>
        <li>{t('setup.ready.admin')}</li>
        <li>{t('setup.ready.offline')}</li>
      </ul>
      {action.error !== null && <ErrorNote error={action.error} />}
      <Nav
        onBack={onBack}
        nextLabel={t('setup.ready.start')}
        busy={action.busy === 'done'}
        onNext={async () => {
          if (await action.run('done', completeSetup)) onDone()
        }}
      />
    </>
  )
}
