import type { PresentedError } from '../generated/contracts'
import { GuiApiError } from './errors'

export interface TransportOptions {
  signal?: AbortSignal
  retrySafeRead?: boolean
}

export interface GuiTransport {
  get<T>(path: string, options?: TransportOptions): Promise<T>
  post<T>(path: string, body: unknown, options?: TransportOptions): Promise<T>
  postForm<T>(path: string, body: FormData, options?: TransportOptions): Promise<T>
}

type FetchLike = typeof fetch
const defaultFetch: FetchLike = (input, init) => globalThis.fetch(input, init)

function isPresentedError(value: unknown): value is PresentedError {
  if (!value || typeof value !== 'object') return false
  const row = value as Record<string, unknown>
  return typeof row.code === 'string' && typeof row.message === 'string'
}

export class FetchGuiTransport implements GuiTransport {
  constructor(
    private readonly baseUrl = '',
    private readonly fetchImpl: FetchLike = defaultFetch,
  ) {}

  get<T>(path: string, options: TransportOptions = {}): Promise<T> {
    return this.request<T>('GET', path, undefined, { retrySafeRead: true, ...options })
  }

  post<T>(path: string, body: unknown, options: TransportOptions = {}): Promise<T> {
    return this.request<T>('POST', path, JSON.stringify(body), options, 'application/json')
  }

  postForm<T>(path: string, body: FormData, options: TransportOptions = {}): Promise<T> {
    return this.request<T>('POST', path, body, options)
  }

  private async request<T>(
    method: string,
    path: string,
    body: BodyInit | undefined,
    options: TransportOptions,
    contentType?: string,
  ): Promise<T> {
    const attempts = method === 'GET' && options.retrySafeRead ? 2 : 1
    let lastNetworkError: unknown
    for (let attempt = 0; attempt < attempts; attempt += 1) {
      try {
        const headers: Record<string, string> = {}
        if (contentType) headers['Content-Type'] = contentType
        if (method !== 'GET') headers['X-Requested-With'] = 'NovelGUI'
        const response = await this.fetchImpl(`${this.baseUrl}${path}`, {
          method,
          body,
          credentials: 'same-origin',
          headers,
          signal: options.signal,
        })
        const payload: unknown = await response.json().catch(() => ({}))
        if (!response.ok) {
          const error = payload && typeof payload === 'object'
            ? (payload as { error?: unknown }).error
            : null
          throw new GuiApiError(
            response.status,
            isPresentedError(error) ? error : null,
            `Request failed (${response.status})`,
          )
        }
        return payload as T
      } catch (error) {
        if (error instanceof GuiApiError || options.signal?.aborted) throw error
        lastNetworkError = error
      }
    }
    throw new GuiApiError(0, null, lastNetworkError instanceof Error ? lastNetworkError.message : 'Network request failed')
  }
}

export function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== '') search.set(key, String(value))
  }
  const rendered = search.toString()
  return rendered ? `?${rendered}` : ''
}
