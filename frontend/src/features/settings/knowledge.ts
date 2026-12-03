import type { KnowledgeSettings } from '../../api/types'
import type { FieldErrors } from './form'

/** Knowledge settings form state: optional numbers are edited as text ("" = not set). */
export interface KnowledgeDraft {
  mode: KnowledgeSettings['mode']
  top_k: string
  retrieval_mode: KnowledgeSettings['retrieval_mode']
  min_similarity: string
  knowledge_budget_tokens: string
  strict_citations: boolean
}

export const TOP_K_MAX = 10

export function toKnowledgeDraft(s: KnowledgeSettings): KnowledgeDraft {
  return {
    mode: s.mode,
    top_k: String(s.top_k),
    retrieval_mode: s.retrieval_mode,
    min_similarity: s.min_similarity === null ? '' : String(s.min_similarity),
    knowledge_budget_tokens: s.knowledge_budget_tokens === null ? '' : String(s.knowledge_budget_tokens),
    strict_citations: s.strict_citations,
  }
}

function optionalNumber(text: string): number | null {
  return text.trim() === '' ? null : Number(text.trim().replace(',', '.'))
}

export function fromKnowledgeDraft(d: KnowledgeDraft): KnowledgeSettings {
  return {
    mode: d.mode,
    top_k: Number(d.top_k),
    retrieval_mode: d.retrieval_mode,
    min_similarity: optionalNumber(d.min_similarity),
    knowledge_budget_tokens: optionalNumber(d.knowledge_budget_tokens),
    strict_citations: d.strict_citations,
  }
}

export function validateKnowledge(d: KnowledgeDraft): FieldErrors<KnowledgeDraft> {
  const errors: FieldErrors<KnowledgeDraft> = {}
  const inRange = (text: string, min: number, max: number, integer: boolean) => {
    const value = optionalNumber(text)
    return value === null || (Number.isFinite(value) && value >= min && value <= max && (!integer || Number.isInteger(value)))
  }
  if (d.top_k.trim() === '' || !inRange(d.top_k, 1, TOP_K_MAX, true)) {
    errors.top_k = { key: 'validation.number', params: { min: 1, max: TOP_K_MAX } }
  }
  if (!inRange(d.min_similarity, 0, 1, false)) {
    errors.min_similarity = { key: 'validation.number', params: { min: 0, max: 1 } }
  }
  if (!inRange(d.knowledge_budget_tokens, 200, 100_000, true)) {
    errors.knowledge_budget_tokens = { key: 'validation.number', params: { min: 200, max: 100000 } }
  }
  return errors
}
