import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ApiError } from '../../api/client'
import { useI18n } from '../../i18n/context'

// Small building blocks shared by the administration pages.

export function AdminPage({
  title,
  intro,
  actions,
  children,
}: {
  title: string
  intro?: string
  actions?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-6 px-4 py-6">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-xl font-semibold">{title}</h2>
          {intro && <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{intro}</p>}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </div>
      {children}
    </div>
  )
}

export function Card({ title, children, actions }: { title?: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-center gap-2">
          {title && <h3 className="min-w-0 flex-1 font-semibold">{title}</h3>}
          {actions}
        </div>
      )}
      {children}
    </section>
  )
}

type Tone = 'primary' | 'default' | 'danger'

const BUTTON: Record<Tone, string> = {
  primary: 'bg-indigo-600 text-white hover:bg-indigo-500',
  default: 'border border-slate-300 hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800',
  danger: 'border border-red-300 text-red-700 hover:bg-red-50 dark:border-red-900 dark:text-red-300 dark:hover:bg-red-950',
}

export function Button({
  tone = 'default',
  busy = false,
  disabled,
  onClick,
  children,
  type = 'button',
  small = false,
}: {
  tone?: Tone
  busy?: boolean
  disabled?: boolean
  onClick?: () => void
  children: ReactNode
  type?: 'button' | 'submit'
  small?: boolean
}) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      className={
        `${small ? 'px-2.5 py-1 text-xs' : 'px-3 py-1.5 text-sm'} rounded-xl font-medium whitespace-nowrap disabled:opacity-40 ` +
        BUTTON[tone]
      }
    >
      {children}
    </button>
  )
}

export function Loading() {
  const { t } = useI18n()
  return (
    <p className="text-sm text-slate-500" role="status">
      {t('admin.loading')}
    </p>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="py-6 text-center text-sm text-slate-500 dark:text-slate-400">{children}</p>
}

/** An API error in the user's language, with a retry button when one is given. */
export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t, errorText } = useI18n()
  const text =
    error instanceof ApiError ? errorText(error.code, error.message) : t('error.unexpected')
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200"
    >
      <span className="min-w-0 flex-1">{text}</span>
      {onRetry && (
        <button onClick={onRetry} className="font-medium underline underline-offset-2">
          {t('admin.retry')}
        </button>
      )}
    </div>
  )
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'success' | 'warning'; children: ReactNode }) {
  const color = {
    info: 'border-sky-200 bg-sky-50 text-sky-900 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-100',
    success: 'border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-100',
    warning: 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-100',
  }[tone]
  return <div className={`rounded-lg border px-3 py-2 text-sm ${color}`}>{children}</div>
}

export function ProgressBar({ value, label }: { value: number; label: string }) {
  const percent = Math.max(0, Math.min(100, value))
  return (
    <div
      className="h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
      role="progressbar"
      aria-valuenow={Math.round(percent)}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-label={label}
    >
      <div className="h-full bg-indigo-500 transition-[width]" style={{ width: `${percent}%` }} />
    </div>
  )
}

export interface ConfirmOptions {
  title: string
  body?: ReactNode
  confirmLabel: string
  danger?: boolean
  // The user must type this word to confirm (for restoring a backup).
  typeToConfirm?: string
}

export function ConfirmDialog({ options, onClose }: { options: ConfirmOptions; onClose: (ok: boolean) => void }) {
  const { t } = useI18n()
  const ref = useRef<HTMLDialogElement>(null)
  const [typed, setTyped] = useState('')
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  const ready = !options.typeToConfirm || typed.trim().toUpperCase() === options.typeToConfirm.toUpperCase()
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        onClose(false)
      }}
      className="m-auto w-[min(32rem,calc(100vw-2rem))] rounded-2xl border border-slate-200 bg-white p-0 text-slate-900 backdrop:bg-black/40 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
    >
      <form
        method="dialog"
        className="flex flex-col gap-4 p-5"
        onSubmit={(e) => {
          e.preventDefault()
          if (ready) onClose(true)
        }}
      >
        <h3 className="text-lg font-semibold">{options.title}</h3>
        {options.body && <div className="text-sm text-slate-600 dark:text-slate-300">{options.body}</div>}
        {options.typeToConfirm && (
          <label className="flex flex-col gap-1.5 text-sm">
            <span>{t('admin.typeToConfirm', { word: options.typeToConfirm })}</span>
            <input
              autoFocus
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              className="rounded-lg border border-slate-300 bg-transparent px-3 py-2 outline-none focus:border-indigo-500 dark:border-slate-700"
            />
          </label>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={() => onClose(false)}>{t('admin.cancel')}</Button>
          <Button type="submit" tone={options.danger ? 'danger' : 'primary'} disabled={!ready}>
            {options.confirmLabel}
          </Button>
        </div>
      </form>
    </dialog>
  )
}
