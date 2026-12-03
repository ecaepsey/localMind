import type { DocumentStatus } from '../../api/types'
import type { MessageKey } from '../../i18n/messages'
import type { Params, Translate } from '../../i18n/translate'

// Keep in sync with backend/src/localmind/modules/documents/formats.py.
export const ACCEPTED_EXTENSIONS = ['.pdf', '.md', '.markdown', '.txt']
export const ACCEPT_ATTRIBUTE = ACCEPTED_EXTENSIONS.join(',')

export const STATUS_KEYS: Record<DocumentStatus, MessageKey> = {
  uploaded: 'kb.status.uploaded',
  processing: 'kb.status.processing',
  processed: 'kb.status.processed',
  failed: 'kb.status.failed',
}

/** Waiting or being processed: the UI keeps refreshing while any document is in this state. */
export function isPending(status: DocumentStatus): boolean {
  return status === 'uploaded' || status === 'processing'
}

export function formatSize(bytes: number, t: Translate): string {
  if (bytes < 1024) return t('size.b', { n: bytes })
  if (bytes < 1024 * 1024) return t('size.kb', { n: round(bytes / 1024) })
  return t('size.mb', { n: round(bytes / (1024 * 1024)) })
}

function round(value: number): string {
  return value < 10 ? value.toFixed(1).replace(/\.0$/, '') : String(Math.round(value))
}

export function formatDate(iso: string, locale: string): string {
  return new Date(iso).toLocaleString(locale === 'ru' ? 'ru-RU' : 'en-GB', {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

export interface Problem {
  key: MessageKey
  params?: Params
}

/** Checks done before uploading; the server checks again, including the content. */
export function checkFile(file: { name: string; size: number }, maxBytes: number, t: Translate): Problem | null {
  const dot = file.name.lastIndexOf('.')
  const extension = dot >= 0 ? file.name.slice(dot).toLowerCase() : ''
  if (!ACCEPTED_EXTENSIONS.includes(extension)) return { key: 'kb.upload.unsupported' }
  if (file.size > maxBytes) return { key: 'kb.upload.tooLarge', params: { size: formatSize(maxBytes, t) } }
  return null
}

export function totalPages(total: number, limit: number): number {
  return Math.max(1, Math.ceil(total / limit))
}
