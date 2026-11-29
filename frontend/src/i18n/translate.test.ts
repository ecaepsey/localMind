import { describe, expect, it } from 'vitest'
import { en, ru, type MessageKey } from './messages'
import { errorText, translate } from './translate'

const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort()

describe('messages', () => {
  it('Russian translates every key, with the same placeholders', () => {
    for (const key of Object.keys(en) as MessageKey[]) {
      expect(ru[key].trim(), key).not.toBe('')
      expect(placeholders(ru[key]), key).toEqual(placeholders(en[key]))
    }
  })
})

describe('translate', () => {
  it('fills placeholders', () => {
    expect(translate('ru', 'validation.tooLong', { length: 210, max: 200 })).toBe('Слишком длинно: 210 из 200 символов.')
    expect(translate('en', 'status.modelMissing', { model: 'qwen3:4b' })).toBe('Model qwen3:4b not installed')
  })

  it('leaves unknown placeholders visible', () => {
    expect(translate('en', 'status.modelMissing')).toBe('Model {model} not installed')
  })
})

describe('errorText', () => {
  it('translates known error codes in Russian', () => {
    expect(errorText('ru', 'ai_runtime_unavailable', 'The AI runtime is not reachable.')).toBe(
      'AI-среда недоступна. Убедитесь, что Ollama запущена.',
    )
  })

  it('keeps the more specific server message in English', () => {
    expect(errorText('en', 'model_not_found', "Model 'qwen3:4b' is not installed in the AI runtime.")).toBe(
      "Model 'qwen3:4b' is not installed in the AI runtime.",
    )
  })

  it('falls back to the server message for unknown codes, then to a generic message', () => {
    expect(errorText('ru', 'new_code', 'Server text')).toBe('Server text')
    expect(errorText('ru', 'new_code', '')).toBe('Непредвиденная ошибка.')
  })
})
