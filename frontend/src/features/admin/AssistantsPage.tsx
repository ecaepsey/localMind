import { useState } from 'react'
import {
  createAssistant,
  deleteAssistant,
  listAssistants,
  listCollections,
  makeDefaultAssistant,
  updateAssistant,
} from '../../api/client'
import type { Assistant, AssistantInput, Collection, KnowledgeSettings } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { AssistantFields, KnowledgeFields } from '../settings/fields'
import { fromAssistantDraft, toAssistantDraft, validateAssistant, type AssistantDraft } from '../settings/form'
import { fromKnowledgeDraft, toKnowledgeDraft, validateKnowledge, type KnowledgeDraft } from '../settings/knowledge'
import { AdminPage, Button, Card, ErrorNote, Loading, Notice } from './ui'
import { useAction, useLoad } from './hooks'
import { useConfirm } from './useConfirm'

const DEFAULT_KNOWLEDGE: KnowledgeSettings = {
  mode: 'knowledge_only',
  top_k: 5,
  retrieval_mode: 'hybrid',
  min_similarity: null,
  knowledge_budget_tokens: null,
  strict_citations: false,
}

interface Draft {
  assistant: AssistantDraft
  knowledge: KnowledgeDraft
  // null: every enabled document.
  collections: string[] | null
}

function toDraft(a: Assistant | null): Draft {
  return {
    assistant: toAssistantDraft(a ?? { name: '', system_prompt: '', responsibilities: [], response_rules: [] }),
    knowledge: toKnowledgeDraft(a?.knowledge ?? DEFAULT_KNOWLEDGE),
    collections: a ? a.collection_ids : null,
  }
}

function fromDraft(d: Draft): AssistantInput {
  return { ...fromAssistantDraft(d.assistant), knowledge: fromKnowledgeDraft(d.knowledge), collection_ids: d.collections }
}

export function AssistantsPage() {
  const { t } = useI18n()
  const assistants = useLoad(listAssistants)
  const collections = useLoad(listCollections)
  const action = useAction()
  const { confirm, dialog } = useConfirm()
  // An assistant id, "new", or null when no editor is open.
  const [editing, setEditing] = useState<number | 'new' | null>(null)
  const names = new Map((collections.data ?? []).map((c) => [c.id, c]))

  const remove = async (a: Assistant) => {
    const ok = await confirm({
      title: t('assistants.deleteTitle', { name: displayName(a, t) }),
      body: t('assistants.deleteBody'),
      confirmLabel: t('assistants.delete'),
      danger: true,
    })
    if (ok && (await action.run(`delete-${a.id}`, () => deleteAssistant(a.id)))) assistants.refresh()
  }

  const editor = (a: Assistant | null) => (
    <AssistantEditor
      key={a?.id ?? 'new'}
      initial={a}
      collections={collections.data ?? []}
      onCancel={() => setEditing(null)}
      onSaved={() => {
        setEditing(null)
        assistants.refresh()
        collections.refresh()
      }}
    />
  )

  return (
    <AdminPage
      title={t('assistants.title')}
      intro={t('assistants.intro')}
      actions={
        editing === null && (
          <Button tone="primary" onClick={() => setEditing('new')}>
            {t('assistants.new')}
          </Button>
        )
      }
    >
      {dialog}
      {editing === 'new' && editor(null)}
      {action.error !== null && <ErrorNote error={action.error} />}
      {assistants.error !== null && <ErrorNote error={assistants.error} onRetry={assistants.refresh} />}
      {!assistants.data ? (
        assistants.error === null && <Loading />
      ) : (
        <ul className="flex flex-col gap-3">
          {assistants.data.map((a) =>
            editing === a.id ? (
              <li key={a.id}>{editor(a)}</li>
            ) : (
              <li
                key={a.id}
                className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
              >
                <div className="flex flex-wrap items-start gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-center gap-2 font-medium">
                      {displayName(a, t)}
                      {a.is_default && (
                        <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-xs font-medium text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200">
                          {t('assistants.default')}
                        </span>
                      )}
                    </p>
                    <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{t(`kmode.${a.knowledge.mode}`)}</p>
                    <Scope assistant={a} names={names} />
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button small onClick={() => setEditing(a.id)} disabled={editing !== null}>
                      {t('assistants.edit')}
                    </Button>
                    {!a.is_default && (
                      <>
                        <Button
                          small
                          busy={action.busy === `default-${a.id}`}
                          onClick={async () => {
                            if (await action.run(`default-${a.id}`, () => makeDefaultAssistant(a.id))) assistants.refresh()
                          }}
                        >
                          {t('assistants.makeDefault')}
                        </Button>
                        <Button small tone="danger" busy={action.busy === `delete-${a.id}`} onClick={() => void remove(a)}>
                          {t('assistants.delete')}
                        </Button>
                      </>
                    )}
                  </div>
                </div>
              </li>
            ),
          )}
        </ul>
      )}
    </AdminPage>
  )
}

function displayName(a: Pick<Assistant, 'name'>, t: ReturnType<typeof useI18n>['t']): string {
  return a.name || t('assistants.unnamed')
}

function Scope({ assistant, names }: { assistant: Assistant; names: Map<string, Collection> }) {
  const { t } = useI18n()
  if (assistant.knowledge.mode === 'general') {
    return <p className="mt-1 text-xs text-slate-500">{t('assistants.scope.none')}</p>
  }
  if (assistant.collection_ids === null) {
    return <p className="mt-1 text-xs text-slate-500">{t('assistants.scope.all')}</p>
  }
  const selected = assistant.collection_ids.map((id) => names.get(id)).filter((c): c is Collection => Boolean(c))
  const ready = selected.reduce((sum, c) => sum + c.ready_count, 0)
  return (
    <div className="mt-1 flex flex-col gap-1 text-xs text-slate-500">
      <p>
        {t('assistants.scope.collections')}{' '}
        {selected.length ? selected.map((c) => c.name).join(', ') : t('assistants.scope.noCollections')}
      </p>
      {ready === 0 && (
        <p className="font-medium text-amber-700 dark:text-amber-300">{t('assistants.scope.empty')}</p>
      )}
    </div>
  )
}

function AssistantEditor({
  initial,
  collections,
  onCancel,
  onSaved,
}: {
  initial: Assistant | null
  collections: Collection[]
  onCancel: () => void
  onSaved: () => void
}) {
  const { t } = useI18n()
  const [draft, setDraft] = useState<Draft>(() => toDraft(initial))
  const action = useAction()
  const assistantErrors = validateAssistant(draft.assistant)
  const knowledgeErrors = validateKnowledge(draft.knowledge)
  const invalid = Object.keys(assistantErrors).length > 0 || Object.keys(knowledgeErrors).length > 0
  const setAssistant = <K extends keyof AssistantDraft>(key: K, value: AssistantDraft[K]) =>
    setDraft((d) => ({ ...d, assistant: { ...d.assistant, [key]: value } }))
  const setKnowledge = <K extends keyof KnowledgeDraft>(key: K, value: KnowledgeDraft[K]) =>
    setDraft((d) => ({ ...d, knowledge: { ...d.knowledge, [key]: value } }))
  const toggle = (id: string) =>
    setDraft((d) => {
      const current = d.collections ?? []
      return { ...d, collections: current.includes(id) ? current.filter((c) => c !== id) : [...current, id] }
    })

  return (
    <Card title={initial ? t('assistants.editTitle') : t('assistants.newTitle')}>
      <form
        className="flex flex-col gap-5"
        onSubmit={async (e) => {
          e.preventDefault()
          if (invalid) return
          const input = fromDraft(draft)
          const ok = await action.run('save', () =>
            initial ? updateAssistant(initial.id, input) : createAssistant(input),
          )
          if (ok) onSaved()
        }}
      >
        <div className="flex flex-col gap-4">
          <AssistantFields draft={draft.assistant} set={setAssistant} errors={assistantErrors} />
        </div>
        <fieldset className="flex flex-col gap-4 border-t border-slate-200 pt-4 dark:border-slate-800">
          <legend className="sr-only">{t('settings.knowledge.title')}</legend>
          <h4 className="font-medium">{t('settings.knowledge.title')}</h4>
          <KnowledgeFields
            draft={draft.knowledge}
            set={setKnowledge}
            errors={knowledgeErrors}
            name={`knowledge-mode-${initial?.id ?? 'new'}`}
          />
        </fieldset>
        {draft.knowledge.mode !== 'general' && (
          <fieldset className="flex flex-col gap-3 border-t border-slate-200 pt-4 dark:border-slate-800">
            <h4 className="font-medium">{t('assistants.access')}</h4>
            <p className="-mt-2 text-sm text-slate-500 dark:text-slate-400">{t('assistants.accessHint')}</p>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="radio"
                checked={draft.collections === null}
                onChange={() => setDraft((d) => ({ ...d, collections: null }))}
              />
              {t('assistants.access.all')}
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="radio"
                checked={draft.collections !== null}
                onChange={() => setDraft((d) => ({ ...d, collections: d.collections ?? [] }))}
              />
              {t('assistants.access.selected')}
            </label>
            {draft.collections !== null &&
              (collections.length === 0 ? (
                <Notice tone="warning">{t('assistants.access.noCollections')}</Notice>
              ) : (
                <div className="ml-6 flex flex-col gap-1.5">
                  {collections.map((c) => (
                    <label key={c.id} className="flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={draft.collections?.includes(c.id) ?? false} onChange={() => toggle(c.id)} />
                      <span>{c.name}</span>
                      <span className="text-xs text-slate-500">{t('assistants.access.ready', { count: c.ready_count })}</span>
                    </label>
                  ))}
                  {draft.collections.length === 0 && (
                    <p className="text-xs text-amber-700 dark:text-amber-300">{t('assistants.access.none')}</p>
                  )}
                </div>
              ))}
            <p className="text-xs text-slate-500 dark:text-slate-400">{t('assistants.accessNote')}</p>
          </fieldset>
        )}
        {action.error !== null && <ErrorNote error={action.error} />}
        <div className="flex gap-2">
          <Button type="submit" tone="primary" busy={action.busy === 'save'} disabled={invalid}>
            {t('assistants.save')}
          </Button>
          <Button onClick={onCancel}>{t('admin.cancel')}</Button>
        </div>
      </form>
    </Card>
  )
}
