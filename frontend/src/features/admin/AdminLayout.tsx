import type { ReactNode } from 'react'
import { useI18n } from '../../i18n/context'
import { ADMIN_PATHS, SECTIONS, type AdminSection } from './paths'

export function AdminLayout({
  section,
  onNavigate,
  children,
}: {
  section: AdminSection
  onNavigate: (path: string) => void
  children: ReactNode
}) {
  const { t } = useI18n()
  return (
    <div className="flex min-h-0 flex-1 flex-col md:flex-row">
      <nav
        aria-label={t('admin.nav.label')}
        className="flex shrink-0 gap-1 overflow-x-auto border-b border-slate-200 px-3 py-2 md:w-56 md:flex-col md:overflow-visible md:border-r md:border-b-0 md:px-3 md:py-4 dark:border-slate-800"
      >
        {SECTIONS.map(([key, label]) => (
          <a
            key={key}
            href={ADMIN_PATHS[key]}
            onClick={(e) => {
              e.preventDefault()
              onNavigate(ADMIN_PATHS[key])
            }}
            aria-current={section === key ? 'page' : undefined}
            className={
              'rounded-lg px-3 py-1.5 text-sm whitespace-nowrap ' +
              (section === key
                ? 'bg-slate-200 font-medium dark:bg-slate-800'
                : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800')
            }
          >
            {t(label)}
          </a>
        ))}
      </nav>
      <div className="min-h-0 min-w-0 flex-1 overflow-y-auto">{children}</div>
    </div>
  )
}
