import type { CitationInfo, SourceRef } from '../../api/types'

const CITATION = /\[S(\d+)\]/g
const FENCE = /(```[\s\S]*?(?:```|$)|`[^`\n]*`)/g
export const CITE_PREFIX = '#cite-'

/**
 * Turn the server's citation markers ([S1]) into Markdown links ([[1]](#cite-S1)) that the
 * renderer shows as clickable source numbers. Code blocks and inline code are left as is.
 */
export function linkCitations(markdown: string): string {
  return markdown
    .split(FENCE)
    .map((part, i) => (i % 2 === 1 ? part : part.replace(CITATION, (_, n: string) => `[\\[${n}\\]](${CITE_PREFIX}S${n})`)))
    .join('')
}

/** Sources to list under an answer: the cited ones in order of their numbers. */
export function citedSources(citations: CitationInfo[] | undefined): CitationInfo[] {
  return (citations ?? []).filter((c) => c.cited).sort((a, b) => a.number - b.number)
}

/** The source for a clicked number: the stored citation if known, else the streamed reference. */
export function findSource(
  sourceId: string,
  citations: CitationInfo[] | undefined,
  sources: SourceRef[] | undefined,
): CitationInfo | SourceRef | undefined {
  return citations?.find((c) => c.source_id === sourceId) ?? sources?.find((s) => s.source_id === sourceId)
}
