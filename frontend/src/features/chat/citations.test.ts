import { describe, expect, it } from 'vitest'
import type { CitationInfo } from '../../api/types'
import { citedSources, findSource, linkCitations } from './citations'

describe('linkCitations', () => {
  it('links citation markers', () => {
    expect(linkCitations('Host down [S1][S2].')).toBe('Host down [\\[1\\]](#cite-S1)[\\[2\\]](#cite-S2).')
  })

  it('leaves code untouched', () => {
    const text = 'See [S1].\n\n```\nlist[S1] = 2\n```\n\nand `x[S2]` [S3]'
    expect(linkCitations(text)).toBe(
      'See [\\[1\\]](#cite-S1).\n\n```\nlist[S1] = 2\n```\n\nand `x[S2]` [\\[3\\]](#cite-S3)',
    )
  })

  it('ignores other brackets', () => {
    expect(linkCitations('Step [1] and [S] and [s1]')).toBe('Step [1] and [S] and [s1]')
  })
})

function citation(number: number, cited: boolean): CitationInfo {
  return {
    source_id: `S${number}`,
    number,
    cited,
    availability: 'available',
    document_id: 'd',
    chunk_id: number,
    document_name: `doc${number}.pdf`,
    page_start: null,
    page_end: null,
    section_title: null,
    section_path: [],
    excerpt: 'x',
  }
}

describe('sources', () => {
  it('lists cited sources by number', () => {
    expect(citedSources([citation(3, true), citation(1, true), citation(2, false)]).map((c) => c.number)).toEqual([1, 3])
    expect(citedSources(undefined)).toEqual([])
  })

  it('prefers stored citations over streamed references', () => {
    const stored = [citation(1, true)]
    const streamed = [{ ...citation(1, false), document_name: 'streamed.pdf' }, { ...citation(2, false) }]
    expect(findSource('S1', stored, streamed)?.document_name).toBe('doc1.pdf')
    expect(findSource('S2', stored, streamed)?.document_name).toBe('doc2.pdf')
    expect(findSource('S9', stored, streamed)).toBeUndefined()
  })
})
