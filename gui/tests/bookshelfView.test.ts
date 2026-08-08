// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import BookshelfView from '../src/features/bookshelf/BookshelfView.vue'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

const contract = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }

beforeEach(() => localStorage.clear())

async function mountBookshelf(fetchImpl: typeof fetch) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/books', name: 'books', component: BookshelfView },
      { path: '/projects/:storyId', name: 'project-home', component: { template: '<div>Project home</div>' } },
    ],
  })
  await router.push('/books')
  await router.isReady()
  const root = createGuiCompositionRoot({ fetchImpl })
  const wrapper = mount(BookshelfView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } } })
  await flushPromises()
  return { wrapper, router }
}

describe('Bookshelf Phase 6 view', () => {
  it('creates a project through the generated contract while hiding logical IDs from the author form', async () => {
    const requests: Array<{ url: string; method: string; body?: Record<string, unknown> }> = []
    const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method || 'GET'
      requests.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : undefined })
      if (method === 'POST' && url.endsWith('/api/projects')) return new Response(JSON.stringify({
        schema_version: 'project-middleware-v0.1', initialization_id: 'init-a', command_id: 'command-a',
        story_id: 'story-generated', timeline_id: 'main', title: '雾港来信', description: '迟到的信。',
        state: 'FUTURE_READY', current_step: 'verified', failure: null,
        verification: { registry: true, timeline: true, index: true }, capabilities: { retry_project_initialization: false },
        retry_allowed: false, user_message: '项目已创建，可以打开。',
      }), { status: 202, headers: { 'Content-Type': 'application/json' } })
      return new Response(JSON.stringify({ ...contract, books: [], generated_at: null }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    const { wrapper, router } = await mountBookshelf(fetchSpy as unknown as typeof fetch)

    await wrapper.get('button').trigger('click')
    expect(wrapper.find('label[for="project-title"]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('story_id')
    await wrapper.get('#project-title').setValue('雾港来信')
    await wrapper.get('#project-description').setValue('迟到的信。')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    const create = requests.find((request) => request.method === 'POST')
    expect(create?.url).toMatch(/\/api\/projects$/)
    expect(create?.body).toEqual({
      command_id: expect.stringMatching(/^create-project-/),
      project: {
        title: '雾港来信', description: '迟到的信。', story_id: expect.stringMatching(/^story-/),
        initial_timeline_id: 'main', initial_timeline_name: '主时间线', language: 'zh-CN', inherit_shared: true,
      },
    })
    expect(router.currentRoute.value.name).toBe('project-home')
  })

  it('distinguishes incomplete projects and retries only when the server marks failure recoverable', async () => {
    let ready = false
    const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if ((init?.method || 'GET') === 'POST') {
        ready = true
        return new Response(JSON.stringify({
          schema_version: 'project-middleware-v0.1', initialization_id: 'init-failed', command_id: 'command-a', story_id: 'story-a', timeline_id: 'main', title: '雾港来信', description: '',
          state: 'FUTURE_READY', current_step: 'verified', failure: null, verification: { all: true }, capabilities: { retry_project_initialization: false }, retry_allowed: false, user_message: '项目已创建，可以打开。',
        }), { status: 202, headers: { 'Content-Type': 'application/json' } })
      }
      return new Response(JSON.stringify({
        ...contract, generated_at: null, books: [{
          story_id: 'story-a', title: '雾港来信', description: '', ready_to_open: ready,
          initialization: ready ? { initialization_id: 'init-failed', failure: null } : { initialization_id: 'init-failed', failure: { message: '索引验证未完成', recoverable: true } },
          published_summary: null, summary_stale: true,
        }],
      }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    })
    const { wrapper, router } = await mountBookshelf(fetchSpy as unknown as typeof fetch)

    expect(wrapper.text()).toContain('索引验证未完成')
    await wrapper.get('.book-entry-card__actions button').trigger('click')
    await flushPromises()
    expect(fetchSpy.mock.calls.some(([input, init]) => String(input).endsWith('/api/project-initializations/init-failed/retry') && init?.method === 'POST')).toBe(true)
    expect(router.currentRoute.value.name).toBe('project-home')
  })
})
