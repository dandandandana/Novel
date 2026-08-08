import { afterEach, describe, expect, it, vi } from 'vitest'
import { FetchGuiTransport } from '../src/services/transport/fetchTransport'

afterEach(() => vi.unstubAllGlobals())

describe('FetchGuiTransport browser binding', () => {
  it('calls the global fetch boundary without rebinding it to the transport instance', async () => {
    const browserFetch = vi.fn(function (this: unknown) {
      if (this !== globalThis) throw new TypeError('Illegal invocation')
      return Promise.resolve(new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }))
    })
    vi.stubGlobal('fetch', browserFetch)
    const transport = new FetchGuiTransport()
    await expect(transport.get<{ ok: boolean }>('/api/health')).resolves.toEqual({ ok: true })
    expect(browserFetch).toHaveBeenCalledOnce()
  })
})
