import type { MessageKey } from '../../i18n/messages'
import { KNOWLEDGE_PATH } from '../documents/paths'

export const ADMIN_PATHS = {
  dashboard: '/admin',
  documents: KNOWLEDGE_PATH,
  collections: '/admin/collections',
  assistants: '/admin/assistants',
  jobs: '/admin/jobs',
  health: '/admin/health',
  backup: '/admin/backup',
  settings: '/settings',
} as const

export type AdminSection = keyof typeof ADMIN_PATHS

export const SECTIONS: [AdminSection, MessageKey][] = [
  ['dashboard', 'admin.nav.dashboard'],
  ['documents', 'admin.nav.documents'],
  ['collections', 'admin.nav.collections'],
  ['assistants', 'admin.nav.assistants'],
  ['jobs', 'admin.nav.jobs'],
  ['health', 'admin.nav.health'],
  ['backup', 'admin.nav.backup'],
  ['settings', 'admin.nav.settings'],
]

/** The administration section for a path, or null for chat. */
export function adminSection(path: string): AdminSection | null {
  if (path === ADMIN_PATHS.settings) return 'settings'
  if (path === KNOWLEDGE_PATH || path.startsWith(`${KNOWLEDGE_PATH}/`)) return 'documents'
  for (const [section, target] of Object.entries(ADMIN_PATHS) as [AdminSection, string][]) {
    if (section !== 'dashboard' && path === target) return section
  }
  return path === ADMIN_PATHS.dashboard || path.startsWith('/admin/') ? 'dashboard' : null
}
