import { useI18n } from '../../i18n/context'
import type { AssistantDraft, FieldError, FieldErrors } from './form'
import { TOP_K_MAX, type KnowledgeDraft } from './knowledge'
import { LIMITS } from './limits'

// Form fields shared by Settings and the Assistants page.

const MODES = ['knowledge_only', 'assisted', 'general'] as const
const RETRIEVAL_MODES = ['hybrid', 'semantic', 'keyword'] as const

type Setter<Draft> = <K extends keyof Draft>(key: K, value: Draft[K]) => void

export function AssistantFields({
  draft,
  set,
  errors,
}: {
  draft: AssistantDraft
  set: Setter<AssistantDraft>
  errors: FieldErrors<AssistantDraft>
}) {
  const { t } = useI18n()
  return (
    <>
      <TextField
        label={t('settings.assistant.name')}
        placeholder={t('settings.assistant.namePlaceholder')}
        value={draft.name}
        max={LIMITS.assistantName}
        error={errors.name}
        onChange={(v) => set('name', v)}
      />
      <TextField
        label={t('settings.assistant.responsibilities')}
        hint={t('settings.assistant.responsibilitiesHint', { max: LIMITS.listItems })}
        value={draft.responsibilities}
        rows={4}
        error={errors.responsibilities}
        onChange={(v) => set('responsibilities', v)}
      />
      <TextField
        label={t('settings.assistant.rules')}
        hint={t('settings.assistant.rulesHint', { max: LIMITS.listItems })}
        value={draft.response_rules}
        rows={4}
        error={errors.response_rules}
        onChange={(v) => set('response_rules', v)}
      />
      <TextField
        label={t('settings.assistant.systemPrompt')}
        hint={t('settings.assistant.systemPromptHint')}
        value={draft.system_prompt}
        max={LIMITS.systemPrompt}
        rows={5}
        error={errors.system_prompt}
        onChange={(v) => set('system_prompt', v)}
      />
    </>
  )
}

export function KnowledgeFields({
  draft,
  set,
  errors,
  name = 'knowledge-mode',
}: {
  draft: KnowledgeDraft
  set: Setter<KnowledgeDraft>
  errors: FieldErrors<KnowledgeDraft>
  name?: string
}) {
  const { t } = useI18n()
  return (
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
              name={name}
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
            error={errors.min_similarity}
            onChange={(v) => set('min_similarity', v)}
          />
          <TextField
            label={t('settings.knowledge.budget')}
            hint={t('settings.knowledge.budgetHint')}
            value={draft.knowledge_budget_tokens}
            error={errors.knowledge_budget_tokens}
            onChange={(v) => set('knowledge_budget_tokens', v)}
          />
        </div>
      </details>
    </>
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

export function TextField({ label, value, onChange, hint, placeholder, max, rows, error }: TextFieldProps) {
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
