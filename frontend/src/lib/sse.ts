export interface SseEvent {
  event: string
  data: string
}

/**
 * Incremental Server-Sent Events parser for fetch() response bodies.
 * EventSource cannot be used because the chat endpoint is a POST.
 */
export function createSseParser(onEvent: (event: SseEvent) => void) {
  let buffer = ''
  let eventName = ''
  let dataLines: string[] = []

  function dispatch() {
    if (dataLines.length > 0) {
      onEvent({ event: eventName || 'message', data: dataLines.join('\n') })
    }
    eventName = ''
    dataLines = []
  }

  function processLine(line: string) {
    if (line === '') {
      dispatch()
      return
    }
    if (line.startsWith(':')) return
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') eventName = value
    else if (field === 'data') dataLines.push(value)
  }

  return {
    feed(chunk: string) {
      buffer += chunk
      // A trailing "\r" may be the first half of "\r\n"; hold it until the next chunk.
      let heldCr = ''
      if (buffer.endsWith('\r')) {
        buffer = buffer.slice(0, -1)
        heldCr = '\r'
      }
      const lines = buffer.split(/\r\n|\r|\n/)
      buffer = (lines.pop() ?? '') + heldCr
      for (const line of lines) processLine(line)
    },
  }
}
