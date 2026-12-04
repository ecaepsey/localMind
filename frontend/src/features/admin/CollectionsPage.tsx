import { useState } from 'react'
import { createCollection, deleteCollection, listCollections, updateCollection } from '../../api/client'
import type { Collection } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { KNOWLEDGE_PATH } from '../documents/KnowledgeBasePage'
import { AdminPage, Button, Card, Empty, ErrorNote, Loading } from './ui'
import { useAction, useLoad } from './hooks'
import { useConfirm } from './useConfirm'

const NAME_MAX = 100
const DESCRIPTION_MAX = 500

export function CollectionsPage({ onNavigate }: { onNavigate: (path: string) => void }) {
  const { t } = useI18n()
  const collections = useLoad(listCollections)
  const action = useAction()
  const { confirm, dialog } = useConfirm()
  const [editing, setEditing] = useState<string | null>(null)

  const remove = async (c: Collection) => {
    const ok = await confirm({
      title: t('collections.deleteTitle', { name: c.name }),
      body: (
        <>
          <p>{t('collections.deleteBody')}</p>
          {c.assistant_count > 0 && (
            <p className="mt-2 font-medium text-amber-700 dark:text-amber-300">
              {t('collections.deleteAssistants', { count: c.assistant_count })}
            </p>
          )}
        </>
      ),
      confirmLabel: t('collections.delete'),
      danger: true,
    })
    if (ok && (await action.run(`delete-${c.id}`, () => deleteCollection(c.id)))) collections.refresh()
  }

  return (
    <AdminPage title={t('collections.title')} intro={t('collections.intro')}>
      {dialog}
      <Card title={t('collections.new')}>
        <CollectionForm
          key={collections.data?.length ?? 0}
          submitLabel={t('collections.create')}
          onSubmit={async (input) => {
            const ok = await action.run('create', () => createCollection(input))
            if (ok) collections.refresh()
            return ok
          }}
          busy={action.busy === 'create'}
        />
      </Card>
      {action.error !== null && <ErrorNote error={action.error} />}
      {collections.error !== null && <ErrorNote error={collections.error} onRetry={collections.refresh} />}
      {!collections.data ? (
        collections.error === null && <Loading />
      ) : collections.data.length === 0 ? (
        <Empty>{t('collections.empty')}</Empty>
      ) : (
        <ul className="flex flex-col gap-3">
          {collections.data.map((c) => (
            <li
              key={c.id}
              className="rounded-2xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900"
            >
              {editing === c.id ? (
                <CollectionForm
                  initial={c}
                  submitLabel={t('collections.save')}
                  busy={action.busy === `save-${c.id}`}
                  onCancel={() => setEditing(null)}
                  onSubmit={async (input) => {
                    const ok = await action.run(`save-${c.id}`, () => updateCollection(c.id, input))
                    if (ok) {
                      setEditing(null)
                      collections.refresh()
                    }
                    return ok
                  }}
                />
              ) : (
                <div className="flex flex-wrap items-start gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">{c.name}</p>
                    {c.description && <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">{c.description}</p>}
                    <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      {t('collections.counts', {
                        documents: c.document_count,
                        ready: c.ready_count,
                        assistants: c.assistant_count,
                      })}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button small onClick={() => onNavigate(`${KNOWLEDGE_PATH}?collection=${c.id}`)}>
                      {t('collections.showDocuments')}
                    </Button>
                    <Button small onClick={() => setEditing(c.id)}>
                      {t('collections.edit')}
                    </Button>
                    <Button small tone="danger" busy={action.busy === `delete-${c.id}`} onClick={() => void remove(c)}>
                      {t('collections.delete')}
                    </Button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </AdminPage>
  )
}

function CollectionForm({
  initial,
  submitLabel,
  busy,
  onSubmit,
  onCancel,
}: {
  initial?: Collection
  submitLabel: string
  busy: boolean
  onSubmit: (input: { name: string; description: string }) => Promise<boolean>
  onCancel?: () => void
}) {
  const { t } = useI18n()
  const [name, setName] = useState(initial?.name ?? '')
  const [description, setDescription] = useState(initial?.description ?? '')
  const valid = name.trim().length > 0 && name.trim().length <= NAME_MAX && description.trim().length <= DESCRIPTION_MAX
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={async (e) => {
        e.preventDefault()
        if (!valid) return
        if ((await onSubmit({ name: name.trim(), description: description.trim() })) && !initial) {
          setName('')
          setDescription('')
        }
      }}
    >
      <div className="flex flex-col gap-3 sm:flex-row">
        <label className="flex flex-1 flex-col gap-1.5 text-sm">
          <span className="font-medium">{t('collections.name')}</span>
          <input
            value={name}
            maxLength={NAME_MAX}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('collections.namePlaceholder')}
            className="rounded-lg border border-slate-300 bg-transparent px-3 py-2 outline-none focus:border-indigo-500 dark:border-slate-700"
          />
        </label>
        <label className="flex flex-[2] flex-col gap-1.5 text-sm">
          <span className="font-medium">{t('collections.description')}</span>
          <input
            value={description}
            maxLength={DESCRIPTION_MAX}
            onChange={(e) => setDescription(e.target.value)}
            placeholder={t('collections.descriptionPlaceholder')}
            className="rounded-lg border border-slate-300 bg-transparent px-3 py-2 outline-none focus:border-indigo-500 dark:border-slate-700"
          />
        </label>
      </div>
      <div className="flex gap-2">
        <Button type="submit" tone="primary" busy={busy} disabled={!valid}>
          {submitLabel}
        </Button>
        {onCancel && <Button onClick={onCancel}>{t('admin.cancel')}</Button>}
      </div>
    </form>
  )
}
