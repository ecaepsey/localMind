import { describe, expect, it } from 'vitest'
import type { SetupStatus } from '../../api/types'
import { translate } from '../../i18n/translate'
import { modelLabel, runtimeText, STEP_ORDER } from './format'

const t = (key: Parameters<typeof translate>[1], params?: Record<string, string | number>) =>
  translate('en', key, params)

function status(runtime: Partial<SetupStatus['runtime']>): SetupStatus {
  return {
    runtime: {
      state: 'not_installed',
      private: true,
      version: null,
      reachable: false,
      download_bytes: 0,
      download_total: null,
      error_code: null,
      error_message: null,
      ...runtime,
    },
  } as SetupStatus
}

describe('setup wizard text', () => {
  it('has the eight steps in order', () => {
    expect(STEP_ORDER).toEqual(['welcome', 'hardware', 'model', 'download', 'business', 'assistant', 'documents', 'ready'])
  })

  it('names models in plain words', () => {
    expect(modelLabel('qwen3:1.7b', t)).toBe('Balanced (qwen3:1.7b)')
    expect(modelLabel('llama3:8b', t)).toBe('llama3:8b')
  })

  it.each([
    [{ state: 'external' as const, private: false, reachable: true, version: '0.40.19' }, 'Using the Ollama already on this computer (0.40.19)'],
    [{ state: 'not_installed' as const }, 'Will be downloaded'],
    [{ state: 'downloading' as const }, 'Downloading (about 1.7 GB)…'],
    [{ state: 'running' as const, reachable: true }, 'Running'],
    [{ state: 'unsupported' as const }, 'Install Ollama from ollama.com, then press Retry'],
    [{ state: 'unmanaged' as const, private: false }, 'Not running — start Ollama, then press Retry'],
  ])('describes the runtime %#', (runtime, text) => {
    expect(runtimeText(status(runtime), t)).toBe(text)
  })
})
