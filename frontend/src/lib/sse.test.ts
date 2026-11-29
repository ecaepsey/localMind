import { describe, expect, it } from 'vitest'
import { createSseParser, type SseEvent } from './sse'

function parseChunks(chunks: string[]): SseEvent[] {
  const events: SseEvent[] = []
  const parser = createSseParser((e) => events.push(e))
  for (const chunk of chunks) parser.feed(chunk)
  return events
}

const STREAM =
  'event: start\ndata: {"id":"1"}\n\n' +
  'event: token\ndata: {"content":"Hel"}\n\n' +
  'event: done\ndata: {}\n\n'

describe('createSseParser', () => {
  it('parses complete events', () => {
    expect(parseChunks([STREAM])).toEqual([
      { event: 'start', data: '{"id":"1"}' },
      { event: 'token', data: '{"content":"Hel"}' },
      { event: 'done', data: '{}' },
    ])
  })

  it('produces identical events for every possible chunk split', () => {
    const expected = parseChunks([STREAM])
    for (let i = 1; i < STREAM.length; i++) {
      expect(parseChunks([STREAM.slice(0, i), STREAM.slice(i)])).toEqual(expected)
    }
  })

  it('handles one character at a time', () => {
    expect(parseChunks([...STREAM])).toEqual(parseChunks([STREAM]))
  })

  it('handles CRLF line endings split across chunks', () => {
    const crlf = STREAM.replaceAll('\n', '\r\n')
    const expected = parseChunks([STREAM])
    for (let i = 1; i < crlf.length; i++) {
      expect(parseChunks([crlf.slice(0, i), crlf.slice(i)])).toEqual(expected)
    }
  })

  it('joins multi-line data, ignores comments, defaults event name', () => {
    expect(parseChunks([': keepalive\ndata: a\ndata: b\n\n'])).toEqual([
      { event: 'message', data: 'a\nb' },
    ])
  })

  it('does not dispatch an incomplete trailing event', () => {
    expect(parseChunks(['event: token\ndata: {}\n'])).toEqual([])
  })

  it('preserves unicode content', () => {
    expect(parseChunks(['data: {"content":"Привет 👋"}\n\n'])[0].data).toBe(
      '{"content":"Привет 👋"}',
    )
  })
})
