import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  bulkDocuments,
  listDocuments,
  makeDefaultAssistant,
  restoreBackup,
  updateDocument,
} from '../../api/client'
import { translate } from '../../i18n/translate'
import { formatBytes } from './format'
import { issuePath, issueText } from './health'
import { ADMIN_PATHS, adminSection } from './paths'

const t = (key: Parameters<typeof translate>[1], params?: Record<string, string | number>) =>
  translate('en', key, params)

function stubFetch(body: unknown, status = 200) {
  const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(() =>
    Promise.resolve(Response.json(body, { status })),
  )
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('administration routing', () => {
  it.each([
    ['/admin', 'dashboard'],
    ['/admin/unknown', 'dashboard'],
    ['/admin/collections', 'collections'],
    ['/admin/assistants', 'assistants'],
    ['/admin/jobs', 'jobs'],
    ['/admin/health', 'health'],
    ['/admin/backup', 'backup'],
    ['/knowledge', 'documents'],
    ['/knowledge/search', 'documents'],
    ['/knowledge/0123', 'documents'],
    ['/settings', 'settings'],
    ['/', null],
    ['/c/abc', null],
  ])('%s is %s', (path, section) => {
    expect(adminSection(path)).toBe(section)
  })
})

describe('health issues', () => {
  it('describes known issues and links to where they are fixed', () => {
    const issue = { code: 'processing_failed', severity: 'attention' as const, count: 3 }
    expect(issueText(issue, t)).toBe('3 document(s) could not be read.')
    expect(issuePath(issue)).toBe(ADMIN_PATHS.jobs)
    expect(issuePath({ code: 'database_damaged', severity: 'problem', count: null })).toBe(ADMIN_PATHS.backup)
  })

  it('falls back to the code for issues the interface does not know', () => {
    const issue = { code: 'something_new', severity: 'info' as const, count: null }
    expect(issueText(issue, t)).toBe('something_new')
    expect(issuePath(issue)).toBe(ADMIN_PATHS.health)
  })
})

describe('formatBytes', () => {
  it.each([
    [null, 'en', '—'],
    [512, 'en', '512 B'],
    [1536, 'en', '1.5 KB'],
    [5 * 1024 ** 3, 'en', '5.0 GB'],
    [1536, 'ru', '1,5 КБ'],
    [200 * 1024 ** 2, 'ru', '200 МБ'],
  ])('%s in %s', (bytes, locale, text) => {
    expect(formatBytes(bytes, locale)).toBe(text)
  })
})

describe('administration client', () => {
  it('sends document filters as query parameters', async () => {
    const fetchMock = stubFetch({ items: [] })
    await listDocuments({ q: 'guide', enabled: false, collection: 'none', offset: 0 })
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/documents?q=guide&enabled=false&collection=none&offset=0')
  })

  it('updates documents with PATCH and runs bulk actions', async () => {
    const fetchMock = stubFetch({ succeeded: 2, failed: [] })
    await updateDocument('a1', { enabled: false })
    expect(fetchMock.mock.calls[0]).toEqual([
      '/api/v1/documents/a1',
      { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: '{"enabled":false}' },
    ])
    await bulkDocuments({ action: 'add_to_collection', document_ids: ['a1', 'b2'], collection_id: 'c' })
    expect(JSON.parse(fetchMock.mock.calls[1][1]?.body as string)).toEqual({
      action: 'add_to_collection',
      document_ids: ['a1', 'b2'],
      collection_id: 'c',
    })
  })

  it('confirms restores explicitly and posts without a body where none is needed', async () => {
    const fetchMock = stubFetch({ state: 'running' })
    await restoreBackup('localmind-backup-1.zip')
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/backups/localmind-backup-1.zip/restore')
    expect(fetchMock.mock.calls[0][1]?.body).toBe('{"confirm":true}')
    await makeDefaultAssistant(3)
    expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/assistants/3/default')
    expect(fetchMock.mock.calls[1][1]?.body).toBeUndefined()
  })
})
