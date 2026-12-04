import type { Health, HealthIssue } from '../../api/types'
import { en, type MessageKey } from '../../i18n/messages'
import type { Translate } from '../../i18n/translate'
import { ADMIN_PATHS, type AdminSection } from './paths'

// Where an administrator fixes each health issue, and what the issue says.
const ISSUE_SECTION: Record<string, AdminSection> = {
  ai_runtime_unavailable: 'health',
  chat_model_missing: 'health',
  embedding_model_missing: 'documents',
  embedding_model_unavailable: 'health',
  vector_search_unavailable: 'health',
  processing_failed: 'jobs',
  indexing_failed: 'jobs',
  processing_paused: 'jobs',
  low_disk_space: 'backup',
  assistant_without_documents: 'assistants',
  knowledge_base_empty: 'documents',
  files_missing: 'health',
  database_damaged: 'backup',
  indexes_inconsistent: 'health',
  leftover_files: 'health',
  database_reclaimable: 'health',
}

export function issueText(issue: HealthIssue, t: Translate): string {
  const key = `issue.${issue.code}`
  return key in en ? t(key as MessageKey, { count: issue.count ?? 0 }) : issue.code
}

export function issuePath(issue: HealthIssue): string {
  return ADMIN_PATHS[ISSUE_SECTION[issue.code] ?? 'health']
}

export const HEALTH_KEYS: Record<Health, MessageKey> = {
  good: 'health.good',
  attention: 'health.attention',
  problem: 'health.problem',
}

export const HEALTH_STYLE: Record<Health, string> = {
  good: 'border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-100',
  attention: 'border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-100',
  problem: 'border-red-200 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950 dark:text-red-100',
}

export const SEVERITY_DOT: Record<HealthIssue['severity'], string> = {
  problem: 'bg-red-500',
  attention: 'bg-amber-500',
  info: 'bg-slate-400',
}
