import { useEffect, type ReactNode } from 'react'
import {
  getAssistantConfig,
  getBusinessProfile,
  getKnowledgeSettings,
  saveAssistantConfig,
  saveBusinessProfile,
  saveKnowledgeSettings,
} from '../../api/client'
import type { BusinessProfile } from '../../api/types'
import { useI18n } from '../../i18n/context'
import {
  fromAssistantDraft,
  fromProfileDraft,
  toAssistantDraft,
  toProfileDraft,
  validateAssistant,
  validateProfile,
  type AssistantDraft,
  type FieldError,
} from './form'
import { fromKnowledgeDraft, TOP_K_MAX, toKnowledgeDraft, validateKnowledge, type KnowledgeDraft } from './knowledge'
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
const KNOWLEDGE_FORM = {
  load: getKnowledgeSettings,
  save: saveKnowledgeSettings,
  toDraft: toKnowledgeDraft,
  fromDraft: fromKnowledgeDraft,
  validate: validateKnowledge,
}
const MODES = ['knowledge_only', 'assisted', 'general'] as const
const RETRIEVAL_MODES = ['hybrid', 'semantic', 'keyword'] as const
const ASSISTANT_FORM = {
  load: getAssistantConfig,
  save: saveAssistantConfig,
  toDraft: toAssistantDraft,
  fromDraft: fromAssistantDraft,
  validate: validateAssistant,
}

interface Props {
  onDirtyChange: (dirty: boolean) => void
}

export function SettingsPage({ onDirtyChange }: Props) {
  const { t } = useI18n()
  const profile = useSettingsForm<BusinessProfile, BusinessProfile>(PROFILE_FORM)
  const assistant = useSettingsForm(ASSISTANT_FORM)
  const knowledge = useSettingsForm(KNOWLEDGE_FORM)
  const dirty = profile.dirty || assistant.dirty || knowledge.dirty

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

        <Section
          title={t('settings.assistant.title')}
          form={assistant}
          fields={(draft: AssistantDraft, set) => (
            <>
              <TextField
                label={t('settings.assistant.name')}
                placeholder={t('settings.assistant.namePlaceholder')}
                value={draft.name}
                max={LIMITS.assistantName}
                error={assistant.errors.name}
                onChange={(v) => set('name', v)}
              />
              <TextField
                label={t('settings.assistant.responsibilities')}
                hint={t('settings.assistant.responsibilitiesHint', { max: LIMITS.listItems })}
                value={draft.responsibilities}
                rows={4}
                error={assistant.errors.responsibilities}
                onChange={(v) => set('responsibilities', v)}
              />
              <TextField
                label={t('settings.assistant.rules')}
                hint={t('settings.assistant.rulesHint', { max: LIMITS.listItems })}
                value={draft.response_rules}
                rows={4}
                error={assistant.errors.response_rules}
                onChange={(v) => set('response_rules', v)}
              />
              <TextField
                label={t('settings.assistant.systemPrompt')}
                hint={t('settings.assistant.systemPromptHint')}
                value={draft.system_prompt}
                max={LIMITS.systemPrompt}
                rows={5}
                error={assistant.errors.system_prompt}
                onChange={(v) => set('system_prompt', v)}
              />
            </>
          )}
        />

        <Section
          title={t('settings.knowledge.title')}
          form={knowledge}
          fields={(draft: KnowledgeDraft, set) => (
            <>
              <p className="-mt-2 text-sm text-slate-500 dark:text-slate-400">{t('settings.knowledge.intro')}</p>
              <fieldset className="flex flex-col gap-2">
                {MODES.map((mode) => (
                  <label
                    key={mode}
                    className="flex cursor-pointer gap-3 rounded-xl border border-slate-200 p-3 has-[:checked]:border-indigo-500 dark:border-slate-700"
                  >
                    <input
                      type="radio"
                      name="knowledge-mode"
                      checked={draft.mode === mode}
                      onChange={() => set('mode', mode)}
                      className="mt-1"
                    />
                    <span className="flex flex-col gap-0.5">
                      <span className="text-sm font-medium">{t(`settings.knowledge.${mode}`)}</span>
                      <span className="text-xs text-slate-500 dark:text-slate-400">
                        {t(`settings.knowledge.${mode}Hint`)}
                      </span>
                    </span>
                  </label>
                ))}
              </fieldset>
              <details className="text-sm">
                <summary className="cursor-pointer text-slate-600 dark:text-slate-300">
                  {t('settings.knowledge.advanced')}
                </summary>
                <div className="mt-3 flex flex-col gap-4">
                  <div className="flex flex-wrap gap-4">
                    <label className="flex flex-col gap-1.5">
                      <span className="text-sm font-medium">{t('settings.knowledge.topK')}</span>
                      <select
                        value={draft.top_k}
                        onChange={(e) => set('top_k', e.target.value)}
                        className="rounded-lg border border-slate-300 bg-transparent px-3 py-2 text-sm dark:border-slate-700"
                      >
                        {Array.from({ length: TOP_K_MAX }, (_, i) => String(i + 1)).map((n) => (
                          <option key={n} value={n}>
                            {n}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="flex flex-col gap-1.5">
                      <span className="text-sm font-medium">{t('settings.knowledge.retrievalMode')}</span>
                      <select
                        value={draft.retrieval_mode}
                        onChange={(e) => set('retrieval_mode', e.target.value as KnowledgeDraft['retrieval_mode'])}
                        className="rounded-lg border border-slate-300 bg-transparent px-3 py-2 text-sm dark:border-slate-700"
                      >
                        {RETRIEVAL_MODES.map((m) => (
                          <option key={m} value={m}>
                            {t(`search.mode.${m}`)}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  <label className="flex gap-3">
                    <input
                      type="checkbox"
                      checked={draft.strict_citations}
                      onChange={(e) => set('strict_citations', e.target.checked)}
                      className="mt-1"
                    />
                    <span className="flex flex-col gap-0.5">
                      <span className="text-sm font-medium">{t('settings.knowledge.strict')}</span>
                      <span className="text-xs text-slate-500 dark:text-slate-400">{t('settings.knowledge.strictHint')}</span>
                    </span>
                  </label>
                  <TextField
                    label={t('settings.knowledge.minSimilarity')}
                    hint={t('settings.knowledge.minSimilarityHint')}
                    value={draft.min_similarity}
                    error={knowledge.errors.min_similarity}
                    onChange={(v) => set('min_similarity', v)}
                  />
                  <TextField
                    label={t('settings.knowledge.budget')}
                    hint={t('settings.knowledge.budgetHint')}
                    value={draft.knowledge_budget_tokens}
                    error={knowledge.errors.knowledge_budget_tokens}
                    onChange={(v) => set('knowledge_budget_tokens', v)}
                  />
                </div>
              </details>
            </>
          )}
        />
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

interface TextFieldProps {
  label: string
  value: string
  onChange: (value: string) => void
  hint?: string
  placeholder?: string
  max?: number
  rows?: number
  error?: FieldError
}

function TextField({ label, value, onChange, hint, placeholder, max, rows, error }: TextFieldProps) {
  const { t } = useI18n()
  const className =
    'w-full rounded-lg border bg-transparent px-3 py-2 text-sm outline-none focus:border-indigo-500 ' +
    (error ? 'border-red-400 dark:border-red-700' : 'border-slate-300 dark:border-slate-700')
  return (
    <label className="flex flex-col gap-1.5">
      <span className="flex items-baseline justify-between text-sm font-medium">
        {label}
        {max !== undefined && (
          <span className="text-xs font-normal text-slate-400">
            {value.trim().length}/{max}
          </span>
        )}
      </span>
      {rows ? (
        <textarea
          value={value}
          rows={rows}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          className={`${className} resize-y`}
        />
      ) : (
        <input
          value={value}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          className={className}
        />
      )}
      {error ? (
        <span className="text-xs text-red-600 dark:text-red-400">{t(error.key, error.params)}</span>
      ) : (
        hint && <span className="text-xs text-slate-500 dark:text-slate-400">{hint}</span>
      )}
    </label>
  )
}
