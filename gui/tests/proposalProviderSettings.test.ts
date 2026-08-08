// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import AppearancePanel from '../src/app/shell/AppearancePanel.vue'
import { appearanceControllerKey, createAppearanceController } from '../src/app/preferences/appearance'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

const status = (configured = false) => ({
  provider: 'deepseek',
  base_url: 'https://api.deepseek.com',
  models: { deep: 'deepseek-v4-flash', balanced: 'deepseek-v4-flash', fast: 'deepseek-v4-flash' },
  model: 'deepseek-v4-flash',
  timeout_seconds: 60,
  configured,
  api_key_configured: configured,
  persistence: false,
  reason_code: configured ? null : 'PROPOSAL_BACKEND_UNAVAILABLE',
})

function json(value: unknown, statusCode = 200) {
  return new Response(JSON.stringify(value), { status: statusCode, headers: { 'Content-Type': 'application/json' } })
}

describe('Proposal provider settings', () => {
  it('tests and applies a key without rendering or retaining it after success', async () => {
    const calls: Array<{ path: string; body?: Record<string, unknown> }> = []
    const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://local')
      if (init?.method === 'POST') calls.push({ path: url.pathname, body: JSON.parse(String(init.body)) })
      if (url.pathname === '/api/proposal-provider') return json(status())
      if (url.pathname === '/api/proposal-provider/test') return json({ ok: true, message: 'Connection test succeeded.' })
      if (url.pathname === '/api/proposal-provider/configure') return json({ ok: true, applied: true, message: 'Applied.', status: status(true) })
      throw new Error(`Unexpected request: ${url.pathname}`)
    })
    const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
    const appearance = createAppearanceController({
      storage: { getItem: () => null, setItem: () => undefined },
      matchMedia: () => ({ matches: false }),
      documentElement: document.documentElement,
    })
    const wrapper = mount(AppearancePanel, {
      global: { provide: { [guiRootKey as symbol]: root, [appearanceControllerKey as symbol]: appearance } },
    })
    const bodyInput = (selector: string) => document.body.querySelector(selector) as HTMLInputElement
    const bodyButton = (label: string) => Array.from(document.body.querySelectorAll('button')).find(button => button.textContent?.includes(label)) as HTMLButtonElement
    await vi.waitFor(() => expect(bodyInput('input[type="password"]')).toBeTruthy())
    const passwordInput = bodyInput('input[type="password"]')
    passwordInput.value = 'secret-test-key'
    passwordInput.dispatchEvent(new Event('input', { bubbles: true }))
    const baseInput = bodyInput('input[placeholder="https://api.deepseek.com"]')
    baseInput.value = 'https://api.deepseek.com'
    baseInput.dispatchEvent(new Event('input', { bubbles: true }))
    const modelInput = bodyInput('input[placeholder="DeepSeek model ID"]')
    modelInput.value = 'deepseek-v4-flash'
    modelInput.dispatchEvent(new Event('input', { bubbles: true }))
    bodyButton('测试连接').click()
    await flushPromises()
    bodyButton('应用到当前会话').click()
    await flushPromises()

    expect(calls.map(call => call.path)).toEqual(['/api/proposal-provider/test', '/api/proposal-provider/configure'])
    expect(calls[0].body?.api_key).toBe('secret-test-key')
    expect(calls[0].body?.base_url).toBe('https://api.deepseek.com')
    expect(passwordInput.value).toBe('')
    expect(document.body.textContent).not.toContain('secret-test-key')
    wrapper.unmount()
  })

  it('shows a safe failure message when the connection test is rejected', async () => {
    const fetchSpy = vi.fn(async (input: RequestInfo | URL) => {
      const path = new URL(String(input), 'http://local').pathname
      if (path === '/api/proposal-provider') return json(status())
      if (path === '/api/proposal-provider/test') return json({ ok: false, message: 'Connection test failed.' })
      throw new Error(`Unexpected request: ${path}`)
    })
    const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
    const appearance = createAppearanceController({
      storage: { getItem: () => null, setItem: () => undefined },
      matchMedia: () => ({ matches: false }),
      documentElement: document.documentElement,
    })
    const wrapper = mount(AppearancePanel, {
      global: { provide: { [guiRootKey as symbol]: root, [appearanceControllerKey as symbol]: appearance } },
    })
    await vi.waitFor(() => expect(document.body.querySelector('input[type="password"]')).toBeTruthy())
    const passwordInput = document.body.querySelector('input[type="password"]') as HTMLInputElement
    passwordInput.value = 'secret-test-key'
    passwordInput.dispatchEvent(new Event('input', { bubbles: true }))
    const baseInput = document.body.querySelector('input[placeholder="https://api.deepseek.com"]') as HTMLInputElement
    baseInput.value = 'https://api.deepseek.com'
    baseInput.dispatchEvent(new Event('input', { bubbles: true }))
    const modelInput = document.body.querySelector('input[placeholder="DeepSeek model ID"]') as HTMLInputElement
    modelInput.value = 'deepseek-v4-flash'
    modelInput.dispatchEvent(new Event('input', { bubbles: true }))
    Array.from(document.body.querySelectorAll('button')).find(button => button.textContent?.includes('测试连接'))?.click()
    await flushPromises()
    expect(document.body.querySelector('[role="alert"]')?.textContent).toContain('Connection test failed.')
    wrapper.unmount()
  })
})
