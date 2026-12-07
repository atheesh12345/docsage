import { describe, expect, it } from 'vitest'
import { parseSSE } from './api'

describe('parseSSE', () => {
  it('parses complete events and keeps a partial one for the next read', () => {
    const buf = 'data: {"type":"token","text":"Hel"}\n\ndata: {"type":"token","text":"lo"}\n\ndata: {"type":"do'
    const { events, rest } = parseSSE(buf)
    expect(events).toEqual([
      { type: 'token', text: 'Hel' },
      { type: 'token', text: 'lo' },
    ])
    expect(rest).toBe('data: {"type":"do')
    expect(parseSSE(rest + 'ne"}\n\n').events).toEqual([{ type: 'done' }])
  })
})
