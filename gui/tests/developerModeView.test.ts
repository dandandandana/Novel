// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import DeveloperModeView from '../src/features/developer/DeveloperModeView.vue'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

const overview = {
  schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore', developer_capability_enabled: true,
  story_id: 'story-a', timeline_id: 'main',
  tasks: [{ task_id: 'task-a', status: 'AWAITING_USER_APPROVAL', coordinate: { volume: 1, chapter: 2 } }],
  modules: [
    { module_id: 'lifecycle', label: 'Lifecycle', available: true, lazy: true, heavy: false, reason_code: null },
    { module_id: 'logs', label: 'Logs', available: false, lazy: true, heavy: true, reason_code: 'DIAGNOSTIC_SOURCE_UNAVAILABLE' },
  ],
}

async function mounted() {
  const fetchSpy = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.endsWith('/developer')) return new Response(JSON.stringify(overview), { status: 200, headers: { 'Content-Type': 'application/json' } })
    if (url.endsWith('/modules/lifecycle')) return new Response(JSON.stringify({ schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore', module_id: 'lifecycle', task_id: 'task-a', available: true, reason_code: null, data: { lifecycle: { status: 'AWAITING_USER_APPROVAL' } } }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    throw new Error(`Unexpected request ${url}`)
  })
  const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/projects/:storyId/:timelineId/developer', component: DeveloperModeView }] })
  await router.push('/projects/story-a/main/developer'); await router.isReady()
  const wrapper = mount(DeveloperModeView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } } })
  await flushPromises()
  return { wrapper, fetchSpy }
}

describe('Developer Mode', () => {
  it('loads only the lightweight overview until a module is explicitly opened', async () => {
    const { wrapper, fetchSpy } = await mounted()
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('服务端能力已验证')
    expect(wrapper.text()).toContain('当前证据源未接入')
    const lifecycle = wrapper.findAll('.developer-module-grid button')[0]
    await lifecycle.trigger('click'); await flushPromises()
    expect(fetchSpy).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('AWAITING_USER_APPROVAL')
  })

  it('contains no mutation or bypass controls', async () => {
    const { wrapper } = await mounted()
    expect(wrapper.text()).not.toMatch(/force transition|skip validator|force writeback/i)
    expect(wrapper.findAll('button').every(button => !/批准|写回|跳过/.test(button.text()))).toBe(true)
  })
})
