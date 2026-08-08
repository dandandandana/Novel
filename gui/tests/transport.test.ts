import { describe, expect, it, vi } from 'vitest'
import { FetchGuiTransport } from '../src/services/transport/fetchTransport'
import { GuiApiError } from '../src/services/transport/errors'

describe('structured transport errors', () => {
  it('maps the server error envelope and preserves recoverability', async () => {
    const fetchImpl = vi.fn(async () => new Response(JSON.stringify({
      error: { code: 'SNAPSHOT_STALE', message: 'Refresh', recoverable: true },
    }), { status: 409, headers: { 'Content-Type': 'application/json' } })) as unknown as typeof fetch
    const transport = new FetchGuiTransport('', fetchImpl)
    const error = await transport.post('/api/commands/approve_draft', {}).catch((caught) => caught)
    expect(error).toBeInstanceOf(GuiApiError)
    if (!(error instanceof GuiApiError)) throw new Error('Expected GuiApiError')
    expect(error.status).toBe(409)
    expect(error.presented?.code).toBe('SNAPSHOT_STALE')
    expect(error.recoverable).toBe(true)
  })

  it('retries a network failure only for safe reads', async () => {
    const fetchImpl = vi.fn()
      .mockRejectedValueOnce(new TypeError('offline'))
      .mockResolvedValueOnce(new Response(JSON.stringify({ status: 'ok' }), { status: 200 })) as unknown as typeof fetch
    const transport = new FetchGuiTransport('', fetchImpl)
    await expect(transport.get('/api/health')).resolves.toEqual({ status: 'ok' })
    expect(fetchImpl).toHaveBeenCalledTimes(2)
  })
})
