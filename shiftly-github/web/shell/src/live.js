// Server push over one long response. fetch is used instead of EventSource so the
// sign-in token travels in a header, not in the web address.
export function listen(token, onMessage) {
  const abort = new AbortController()
  let last = ''

  async function run() {
    while (!abort.signal.aborted) {
      try {
        const headers = { Authorization: `Bearer ${token}` }
        if (last) headers['Last-Event-ID'] = last
        const res = await fetch('/api/stream', { headers, signal: abort.signal })
        if (res.status === 401 || res.status === 403) return
        if (!res.ok) throw new Error('stream unavailable')
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
        let buffer = ''
        for (let part = await reader.read(); !part.done; part = await reader.read()) {
          buffer += part.value
          const messages = buffer.split('\n\n')
          buffer = messages.pop()
          for (const message of messages) {
            for (const line of message.split('\n')) {
              if (line.startsWith('id: ')) last = line.slice(4)
              if (line.startsWith('data: ')) onMessage(JSON.parse(line.slice(6)))
            }
          }
        }
      } catch {
        if (abort.signal.aborted) return
        await new Promise(done => setTimeout(done, 3000))
      }
    }
  }

  run()
  return () => abort.abort()
}
