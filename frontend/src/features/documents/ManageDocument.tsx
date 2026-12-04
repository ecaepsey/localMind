import { useRef, useState } from 'react'
import { cancelDocument, listCollections, replaceDocument, updateDocument } from '../../api/client'
import type { DocumentDetail } from '../../api/types'
import { useI18n } from '../../i18n/context'
import { navigate } from '../../lib/navigation'
import { ADMIN_PATHS } from '../admin/paths'
import { Button, ErrorNote } from '../admin/ui'
import { useAction, useLoad } from '../admin/hooks'
import { useConfirm } from '../admin/useConfirm'
import { ACCEPT_ATTRIBUTE, isPending } from './format'

/** Rename, enable or disable, collections, replace with a newer version, cancel processing. */
export function ManageDocument({ doc, onChanged }: { doc: DocumentDetail; onChanged: () => void }) {
  const { t } = useI18n()
  const collections = useLoad(listCollections)
  const action = useAction()
  const { confirm, dialog } = useConfirm()
  const [name, setName] = useState(doc.filename)
  // Checkboxes show the change at once and go back if the server refuses it.
  const [enabled, setEnabled] = useState(doc.enabled)
  const [memberOf, setMemberOf] = useState(doc.collection_ids)
  const fileInput = useRef<HTMLInputElement>(null)

  const save = async (key: string, run: () => Promise<unknown>) => {
    const ok = await action.run(key, run)
    if (ok) onChanged()
    return ok
  }

  const toggleEnabled = async (next: boolean) => {
    setEnabled(next)
    if (!(await save('enabled', () => updateDocument(doc.id, { enabled: next })))) setEnabled(!next)
  }

  const toggleCollection = async (id: string) => {
    const previous = memberOf
    const next = previous.includes(id) ? previous.filter((c) => c !== id) : [...previous, id]
    setMemberOf(next)
    if (!(await save('collections', () => updateDocument(doc.id, { collection_ids: next })))) setMemberOf(previous)
  }

  const replace = async (file: File) => {
    const ok = await confirm({
      title: t('doc.replaceTitle'),
      body: t('doc.replaceBody', { name: file.name }),
      confirmLabel: t('doc.replace'),
    })
    if (ok) await save('replace', () => replaceDocument(doc.id, file))
  }

  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-slate-200 bg-white p-5 text-sm dark:border-slate-800 dark:bg-slate-900">
      {dialog}
      <h3 className="font-semibold">{t('doc.manage')}</h3>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (name.trim() && name.trim() !== doc.filename) {
            void save('rename', () => updateDocument(doc.id, { filename: name.trim() }))
          }
        }}
      >
        <label className="flex min-w-0 flex-1 flex-col gap-1.5">
          <span className="font-medium">{t('doc.name')}</span>
          <input
            value={name}
            maxLength={255}
            onChange={(e) => setName(e.target.value)}
            className="rounded-lg border border-slate-300 bg-transparent px-3 py-2 outline-none focus:border-indigo-500 dark:border-slate-700"
          />
        </label>
        <Button type="submit" busy={action.busy === 'rename'} disabled={!name.trim() || name.trim() === doc.filename}>
          {t('doc.rename')}
        </Button>
      </form>
      <p className="-mt-2 text-xs text-slate-500 dark:text-slate-400">{t('doc.renameHint')}</p>

      <label className="flex items-start gap-3">
        <input
          type="checkbox"
          className="mt-1"
          checked={enabled}
          disabled={action.busy !== null}
          onChange={(e) => void toggleEnabled(e.target.checked)}
        />
        <span className="flex flex-col gap-0.5">
          <span className="font-medium">{t('doc.enabled')}</span>
          <span className="text-xs text-slate-500 dark:text-slate-400">{t('doc.enabledHint')}</span>
        </span>
      </label>

      <div className="flex flex-col gap-1.5">
        <span className="font-medium">{t('doc.collections')}</span>
        {collections.data && collections.data.length === 0 ? (
          <p className="text-xs text-slate-500">
            {t('doc.noCollections')}{' '}
            <a
              href={ADMIN_PATHS.collections}
              onClick={(e) => {
                e.preventDefault()
                navigate(ADMIN_PATHS.collections)
              }}
              className="text-indigo-600 underline underline-offset-2 dark:text-indigo-400"
            >
              {t('doc.createCollection')}
            </a>
          </p>
        ) : (
          <div className="flex flex-wrap gap-x-4 gap-y-1.5">
            {(collections.data ?? []).map((c) => (
              <label key={c.id} className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={memberOf.includes(c.id)}
                  disabled={action.busy !== null}
                  onChange={() => void toggleCollection(c.id)}
                />
                {c.name}
              </label>
            ))}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 pt-4 dark:border-slate-800">
        <input
          ref={fileInput}
          type="file"
          accept={ACCEPT_ATTRIBUTE}
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) void replace(file)
          }}
        />
        <Button busy={action.busy === 'replace'} onClick={() => fileInput.current?.click()}>
          {t('doc.replace')}
        </Button>
        {isPending(doc.status) && (
          <Button
            tone="danger"
            busy={action.busy === 'cancel'}
            onClick={() => void save('cancel', () => cancelDocument(doc.id))}
          >
            {t('doc.cancelProcessing')}
          </Button>
        )}
        <span className="text-xs text-slate-500 dark:text-slate-400">{t('doc.replaceHint')}</span>
      </div>
      {action.error !== null && <ErrorNote error={action.error} />}
    </section>
  )
}
