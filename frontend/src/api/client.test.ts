import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  deleteDocument,
  getBusinessProfile,
  getDocumentIndexing,
  listDocuments,
  reindexKnowledge,
  retryDocument,
  searchKnowledge,
  saveAssistantConfig,
  uploadDocument,
} from './client'

const CONFIG = { name: 'Aida', system_prompt: '', responsibilities: [], response_rules: ['R'] }

function stubFetch(response: Response | Error) {
  const fetchMock = vi.fn(() => (response instanceof Error ? Promise.reject(response) : Promise.resolve(response)))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('configuration client', () => {
  it('saves with PUT and a JSON body', async () => {
    const fetchMock = stubFetch(Response.json(CONFIG))
    await expect(saveAssistantConfig(CONFIG)).resolves.toEqual(CONFIG)
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/assistant', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(CONFIG),
    })
  })

  it('turns the error envelope into an ApiError with the server message', async () => {
    const body = { error: { code: 'configuration_too_long', message: 'Too long.', retryable: false } }
    stubFetch(Response.json(body, { status: 422 }))
    const error = await saveAssistantConfig(CONFIG).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ code: 'configuration_too_long', message: 'Too long.', retryable: false })
  })

  it('reports an unreachable server as a retryable network error', async () => {
    stubFetch(new TypeError('Failed to fetch'))
    await expect(getBusinessProfile()).rejects.toMatchObject({ code: 'network_error', retryable: true })
  })
})

describe('documents client', () => {
  it('builds the list query, leaving out empty values', async () => {
    const fetchMock = vi.fn<typeof fetch>(() => Promise.resolve(Response.json({ items: [] })))
    vi.stubGlobal('fetch', fetchMock)
    await listDocuments({ q: 'руководство', offset: 25, limit: 25, status: undefined })
    expect(fetchMock.mock.calls[0]).toEqual([
      '/api/v1/documents?q=%D1%80%D1%83%D0%BA%D0%BE%D0%B2%D0%BE%D0%B4%D1%81%D1%82%D0%B2%D0%BE&offset=25&limit=25',
      { signal: undefined },
    ])
    await listDocuments({ q: '' })
    expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/documents')
  })

  it('deletes with no response body', async () => {
    const fetchMock = stubFetch(new Response(null, { status: 204 }))
    await expect(deleteDocument('abc')).resolves.toBeUndefined()
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/documents/abc', { method: 'DELETE' })
  })

  it('keeps error details', async () => {
    const body = {
      error: { code: 'document_not_failed', message: 'Only failed.', retryable: false, details: { x: 1 } },
    }
    stubFetch(Response.json(body, { status: 409 }))
    await expect(retryDocument('abc')).rejects.toMatchObject({ code: 'document_not_failed', details: { x: 1 } })
  })
})

class FakeXhr {
  static last: FakeXhr
  method = ''
  url = ''
  status = 0
  response: unknown = null
  responseType = ''
  body: FormData | null = null
  upload: { onprogress: ((event: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = {
    onprogress: null,
  }
  onload: (() => void) | null = null
  onerror: (() => void) | null = null
  onabort: (() => void) | null = null

  constructor() {
    FakeXhr.last = this
  }
  open(method: string, url: string) {
    this.method = method
    this.url = url
  }
  send(body: FormData) {
    this.body = body
  }
  abort() {
    this.onabort?.()
  }
  respond(status: number, response: unknown) {
    this.status = status
    this.response = response
    this.onload?.()
  }
}

describe('uploadDocument', () => {
  const file = new File(['# Guide'], 'guide.md', { type: 'text/markdown' })

  it('posts the file as multipart field "file" and reports progress', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXhr)
    const progress: number[] = []
    const promise = uploadDocument(file, (p) => progress.push(p))
    const xhr = FakeXhr.last
    expect([xhr.method, xhr.url]).toEqual(['POST', '/api/v1/documents'])
    expect((xhr.body?.get('file') as File).name).toBe('guide.md')
    xhr.upload.onprogress?.({ lengthComputable: true, loaded: 50, total: 100 })
    xhr.respond(201, { id: 'abc', status: 'uploaded' })
    await expect(promise).resolves.toEqual({ id: 'abc', status: 'uploaded' })
    expect(progress).toEqual([0.5, 1])
  })

  it('rejects with the error envelope, including details', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXhr)
    const promise = uploadDocument(file, () => {})
    FakeXhr.last.respond(409, {
      error: { code: 'document_duplicate', message: 'Dup.', retryable: false, details: { filename: 'a.md' } },
    })
    await expect(promise).rejects.toMatchObject({ code: 'document_duplicate', details: { filename: 'a.md' } })
  })

  it('reports network failures and plain HTTP errors', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXhr)
    const failed = uploadDocument(file, () => {})
    FakeXhr.last.onerror?.()
    await expect(failed).rejects.toMatchObject({ code: 'network_error', retryable: true })
    const proxy = uploadDocument(file, () => {})
    FakeXhr.last.respond(502, null)
    await expect(proxy).rejects.toMatchObject({ code: 'http_error', retryable: true })
  })

  it('aborts when the signal fires', async () => {
    vi.stubGlobal('XMLHttpRequest', FakeXhr)
    const controller = new AbortController()
    const promise = uploadDocument(file, () => {}, controller.signal)
    controller.abort()
    await expect(promise).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('knowledge client', () => {
  it('asks for indexing of several documents, and skips the request for none', async () => {
    const fetchMock = vi.fn<typeof fetch>(() => Promise.resolve(Response.json({ documents: [] })))
    vi.stubGlobal('fetch', fetchMock)
    await getDocumentIndexing(['a', 'b'])
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/knowledge/indexing?document_id=a&document_id=b')
    await expect(getDocumentIndexing([])).resolves.toEqual([])
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('searches with a JSON POST', async () => {
    const fetchMock = stubFetch(Response.json({ results: [] }))
    await searchKnowledge({ query: 'ошибка 502', mode: 'hybrid', top_k: 5 })
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/knowledge/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query: 'ошибка 502', mode: 'hybrid', top_k: 5 }),
      signal: undefined,
    })
  })

  it('starts reindexing without a response body', async () => {
    const fetchMock = stubFetch(new Response(null, { status: 202 }))
    await expect(reindexKnowledge(true)).resolves.toBeUndefined()
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/knowledge/reindex', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{"rebuild":true}',
    })
  })
})
