import type { DocumentIndexing, IndexingStatus, KnowledgeStatus, RetrievedChunk } from '../../api/types'
import type { Translate } from '../../i18n/translate'

export const SEARCH_PATH = '/knowledge/search'

/** Plain-language search readiness of a document. */
export function indexingLabel(item: DocumentIndexing, t: Translate): string {
  if (item.indexing_status === 'indexing') return t('idx.indexing', { progress: Math.floor(item.progress) })
  return t(`idx.${item.indexing_status}`)
}

/** Statuses that change on their own, so the page keeps refreshing. */
export function isIndexingActive(status: IndexingStatus): boolean {
  return status === 'queued' || status === 'indexing'
}

export function knowledgeBusy(status: KnowledgeStatus): boolean {
  const docs = status.documents
  return (
    status.model.state === 'downloading' ||
    status.rebuild !== null ||
    (docs.queued ?? 0) + (docs.indexing ?? 0) > 0
  )
}

export function pagesLabel(chunk: Pick<RetrievedChunk, 'page_start' | 'page_end'>, t: Translate): string | null {
  if (chunk.page_start === null) return null
  if (chunk.page_end === null || chunk.page_end === chunk.page_start) return t('search.page', { page: chunk.page_start })
  return t('search.pages', { from: chunk.page_start, to: chunk.page_end })
}

export function sourceLabel(chunk: RetrievedChunk, t: Translate): string {
  return [pagesLabel(chunk, t), chunk.section_path.join(' › ') || null].filter(Boolean).join(' — ')
}

export function scoresLabel(chunk: RetrievedChunk, t: Translate): string {
  return t('search.scores', {
    semantic: chunk.semantic_score === null ? '—' : chunk.semantic_score.toFixed(3),
    semanticRank: chunk.semantic_rank ?? '—',
    keywordRank: chunk.keyword_rank ?? '—',
    hybrid: chunk.hybrid_score === null ? '—' : chunk.hybrid_score.toFixed(4),
  })
}
