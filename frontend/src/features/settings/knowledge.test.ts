import { describe, expect, it } from 'vitest'
import { fromKnowledgeDraft, toKnowledgeDraft, validateKnowledge } from './knowledge'

const DEFAULTS = {
  mode: 'knowledge_only' as const,
  top_k: 5,
  retrieval_mode: 'hybrid' as const,
  min_similarity: null,
  knowledge_budget_tokens: null,
  strict_citations: false,
}

describe('knowledge settings form', () => {
  it('round-trips, with empty text for unset numbers', () => {
    const draft = toKnowledgeDraft(DEFAULTS)
    expect(draft).toMatchObject({ top_k: '5', min_similarity: '', knowledge_budget_tokens: '' })
    expect(fromKnowledgeDraft(draft)).toEqual(DEFAULTS)
    expect(fromKnowledgeDraft({ ...draft, min_similarity: '0,45', knowledge_budget_tokens: ' 800 ' })).toMatchObject({
      min_similarity: 0.45,
      knowledge_budget_tokens: 800,
    })
  })

  it('validates ranges', () => {
    const draft = toKnowledgeDraft(DEFAULTS)
    expect(validateKnowledge(draft)).toEqual({})
    expect(Object.keys(validateKnowledge({ ...draft, top_k: '11' }))).toEqual(['top_k'])
    expect(Object.keys(validateKnowledge({ ...draft, top_k: '2.5' }))).toEqual(['top_k'])
    expect(Object.keys(validateKnowledge({ ...draft, top_k: '' }))).toEqual(['top_k'])
    expect(Object.keys(validateKnowledge({ ...draft, min_similarity: '1.5' }))).toEqual(['min_similarity'])
    expect(Object.keys(validateKnowledge({ ...draft, min_similarity: 'abc' }))).toEqual(['min_similarity'])
    expect(Object.keys(validateKnowledge({ ...draft, knowledge_budget_tokens: '100' }))).toEqual([
      'knowledge_budget_tokens',
    ])
  })
})
