import { useEffect, type ReactNode } from 'react'
import {
  getAssistantConfig,
  getBusinessProfile,
  saveAssistantConfig,
  saveBusinessProfile,
} from '../../api/client'
import type { BusinessProfile } from '../../api/types'
import {
  fromAssistantDraft,
  fromProfileDraft,
  toAssistantDraft,
  toProfileDraft,
  validateAssistant,
  validateProfile,
  type AssistantDraft,
} from './form'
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
  const profile = useSettingsForm<BusinessProfile, BusinessProfile>(PROFILE_FORM)
  const assistant = useSettingsForm(ASSISTANT_FORM)
  const dirty = profile.dirty || assistant.dirty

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
          <h2 className="text-xl font-semibold">Settings</h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Tell the assistant about your business and how it should work. Changes apply to the
            next message, no restart needed. They are saved on this computer and do not depend on
            the AI model.
          </p>
        </div>

        <Section
          title="Business profile"
          form={profile}
          fields={(draft, set) => (
            <>
              <TextField
                label="Company name"
                value={draft.company_name}
                max={LIMITS.companyName}
                error={profile.errors.company_name}
                onChange={(v) => set('company_name', v)}
              />
              <TextField
                label="Industry"
                value={draft.industry}
                max={LIMITS.industry}
                error={profile.errors.industry}
                onChange={(v) => set('industry', v)}
              />
              <TextField
                label="Company description"
                hint="What the company does, its products or services, location, opening hours."
                value={draft.description}
                max={LIMITS.description}
                rows={5}
                error={profile.errors.description}
                onChange={(v) => set('description', v)}
              />
              <TextField
                label="Preferred language"
                hint="For example English or Russian. Leave empty to reply in the user's language."
                value={draft.preferred_language}
                max={LIMITS.preferredLanguage}
                error={profile.errors.preferred_language}
                onChange={(v) => set('preferred_language', v)}
              />
            </>
          )}
        />

        <Section
          title="Assistant"
          form={assistant}
          fields={(draft: AssistantDraft, set) => (
            <>
              <TextField
                label="Assistant name"
                value={draft.name}
                max={LIMITS.assistantName}
                error={assistant.errors.name}
                onChange={(v) => set('name', v)}
              />
              <TextField
                label="Responsibilities"
                hint={`What the assistant is responsible for. One per line, up to ${LIMITS.listItems}.`}
                value={draft.responsibilities}
                rows={4}
                error={assistant.errors.responsibilities}
                onChange={(v) => set('responsibilities', v)}
              />
              <TextField
                label="Response rules"
                hint={`Rules every answer must follow. One per line, up to ${LIMITS.listItems}.`}
                value={draft.response_rules}
                rows={4}
                error={assistant.errors.response_rules}
                onChange={(v) => set('response_rules', v)}
              />
              <TextField
                label="Custom system prompt"
                hint="Extra instructions, added after LocalMind's built-in instructions."
                value={draft.system_prompt}
                max={LIMITS.systemPrompt}
                rows={5}
                error={assistant.errors.system_prompt}
                onChange={(v) => set('system_prompt', v)}
              />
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
  const invalid = Object.keys(form.errors).length > 0
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      <h3 className="mb-4 font-semibold">{title}</h3>
      {form.status === 'loading' && <p className="text-sm text-slate-500">Loading…</p>}
      {form.status === 'load-error' && (
        <div role="alert" className="flex items-center gap-3 text-sm text-red-700 dark:text-red-300">
          <span className="flex-1">{form.error}</span>
          <button onClick={form.retryLoad} className="font-medium underline underline-offset-2">
            Retry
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
              {form.error}
            </p>
          )}
          <div className="flex items-center gap-3">
            <button
              type="submit"
              disabled={!form.dirty || invalid || form.status === 'saving'}
              className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
            >
              {form.status === 'saving' ? 'Saving…' : 'Save'}
            </button>
            {form.dirty && <span className="text-sm text-amber-600 dark:text-amber-400">Unsaved changes</span>}
            {!form.dirty && form.justSaved && (
              <span className="text-sm text-emerald-600 dark:text-emerald-400">Saved</span>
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
  max?: number
  rows?: number
  error?: string
}

function TextField({ label, value, onChange, hint, max, rows, error }: TextFieldProps) {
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
          onChange={(e) => onChange(e.target.value)}
          className={`${className} resize-y`}
        />
      ) : (
        <input value={value} onChange={(e) => onChange(e.target.value)} className={className} />
      )}
      {error ? (
        <span className="text-xs text-red-600 dark:text-red-400">{error}</span>
      ) : (
        hint && <span className="text-xs text-slate-500 dark:text-slate-400">{hint}</span>
      )}
    </label>
  )
}
