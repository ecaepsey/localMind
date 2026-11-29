import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, getBusinessProfile, saveAssistantConfig } from './client'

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
