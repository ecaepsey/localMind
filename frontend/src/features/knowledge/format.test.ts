import { describe, expect, it } from 'vitest'
import type { DocumentIndexing, KnowledgeStatus, RetrievedChunk } from '../../api/types'
import { translate } from '../../i18n/translate'
import { indexingLabel, isIndexingActive, knowledgeBusy, pagesLabel, scoresLabel, sourceLabel } from './format'

const ru = (key: Parameters<typeof translate>[1], params?: Record<string, string | number>) =>
  translate('ru', key, params)
const en = (key: Parameters<typeof translate>[1], params?: Record<string, string | number>) =>
  translate('en', key, params)

function item(status: DocumentIndexing['indexing_status'], progress = 0): DocumentIndexing {
  return {
    document_id: 'a',
    indexing_status: status,
    indexed_chunks: 0,
    total_chunks: 0,
    progress,
    error_code: null,
    error_message: null,
  }
}

const CHUNK: RetrievedChunk = {
  chunk_id: 1,
  document_id: 'd',
  document_name: 'guide.pdf',
  chunk_index: 0,
  content: 'x',
  page_start: 12,
  page_end: 12,
  section_title: 'Troubleshooting',
  section_path: ['Guide', 'Troubleshooting'],
  semantic_score: 0.91234,
  semantic_rank: 1,
  keyword_rank: null,
  hybrid_score: 0.016393,
  index_id: 1,
}

describe('knowledge labels', () => {
  it('describes search readiness in plain language', () => {
    expect(indexingLabel(item('indexing', 66.7), ru)).toBe('Подготовка к поиску 66%')
    expect(indexingLabel(item('indexed'), ru)).toBe('Готов к поиску')
    expect(indexingLabel(item('waiting_for_model'), en)).toBe('Waiting for AI model')
    expect(indexingLabel(item('failed'), en)).toBe('Preparing failed')
  })

  it('knows which states change on their own', () => {
    expect(['queued', 'indexing', 'indexed', 'failed', 'waiting_for_model'].map((s) => isIndexingActive(s as never))).toEqual([
      true,
      true,
      false,
      false,
      false,
    ])
  })

  it('shows page and section references', () => {
    expect(pagesLabel(CHUNK, ru)).toBe('Стр. 12')
    expect(pagesLabel({ page_start: 3, page_end: 5 }, en)).toBe('Pages 3–5')
    expect(pagesLabel({ page_start: null, page_end: null }, en)).toBeNull()
    expect(sourceLabel(CHUNK, en)).toBe('Page 12 — Guide › Troubleshooting')
    expect(sourceLabel({ ...CHUNK, page_start: null, section_path: [] }, en)).toBe('')
  })

  it('formats diagnostics with missing ranks', () => {
    expect(scoresLabel(CHUNK, en)).toBe('meaning: 0.912 (#1) · words: #— · combined: 0.0164')
  })
})

describe('knowledgeBusy', () => {
  const base: KnowledgeStatus = {
    model: {
      name: 'bge-m3',
      state: 'ready',
      detail: null,
      installed: true,
      size_bytes: 1,
      download_size_bytes: null,
      download: { status: 'idle', completed_bytes: 0, total_bytes: null, progress: null, error_code: null, error_message: null },
    },
    index: null,
    rebuild: null,
    documents: { indexed: 3 },
    vector_search_available: true,
  }

  it('is busy while downloading, rebuilding or indexing', () => {
    expect(knowledgeBusy(base)).toBe(false)
    expect(knowledgeBusy({ ...base, model: { ...base.model, state: 'downloading' } })).toBe(true)
    expect(knowledgeBusy({ ...base, documents: { queued: 1 } })).toBe(true)
    expect(knowledgeBusy({ ...base, rebuild: { model_name: 'm', indexed_chunks: 1, total_chunks: 2 } })).toBe(true)
  })
})
