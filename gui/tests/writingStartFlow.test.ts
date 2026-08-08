// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import WritingWorkspaceView from '../src/features/writing/WritingWorkspaceView.vue'
import ChapterSceneNavigator from '../src/features/writing/components/ChapterSceneNavigator.vue'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'
import type { ChapterNavigationItem } from '../src/features/writing/model/writingWorkspacePresenter'

const contract = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }
const startAction = {
  ...contract,
  command: 'start_chapter', enabled: true, label: '生成本章正文', description: '根据 Formal Outline 启动 Runtime。',
  danger: 'none', required_fields: ['expected_outline_snapshot_token'], reason_code: null,
}

function directory() {
  return {
    ...contract, story_id: 'story-a', timeline_id: 'main',
    chapters: [{ volume: 1, chapter: 2, scenes: [1], display_status: 'outline_only', working_status: 'outline_only', outline: { status: 'available', outline_snapshot_token: 'outline-a' }, available_actions: [startAction] }],
  }
}

function workspace() {
  return {
    ...contract,
    story: {}, timeline: {}, chapter: { volume: 1, chapter: 2 }, canonical_status: 'none', working_status: 'outline_only', display_status: 'outline_only',
    active_task_id: null, selected_task_id: null, task_history: [],
    outline: { status: 'available', outline_snapshot_token: 'outline-a', documents: [], reason_code: null, target: { volume: 1, chapter: 2, scene: null } },
    draft: {}, review: {}, revision: {}, approval: {}, available_actions: [startAction], snapshot_token: null, production_effect: {}, developer_available: false,
  }
}

async function mountStartView(fetchImpl: typeof fetch, path = '/projects/story-a/main/write') {
  const root = createGuiCompositionRoot({ fetchImpl })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/projects/:storyId/:timelineId/write', component: WritingWorkspaceView }] })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(WritingWorkspaceView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } } })
  await vi.waitFor(() => expect(wrapper.text()).toContain('生成本章正文'))
  return { wrapper, router }
}

describe('Formal Outline writing start flow', () => {
  it('keeps chapter selection at chapter scope even when scenes exist', async () => {
    const chapter: ChapterNavigationItem = { volume: 1, chapter: 2, key: '1:2', label: 'Chapter 2', displayStatus: '', workingStatus: 'outline_only', scenes: [1], outlineStatus: 'available', outlineSnapshotToken: 'outline-a', startAction: null }
    const wrapper = mount(ChapterSceneNavigator, { props: { chapters: [chapter], selected: null, tasks: [] } })
    await wrapper.get('.chapter-button').trigger('click')
    expect(wrapper.emitted('selectCoordinate')?.[0]?.[0]).toEqual({ volume: 1, chapter: 2 })
  })

  it('sends only the start wire fields and keeps the selected task after success', async () => {
    const calls: Array<{ url: string; body?: Record<string, unknown> }> = []
    const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const body = init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : undefined
      calls.push({ url, body })
      if (url.endsWith('/chapters')) return new Response(JSON.stringify(directory()), { status: 200, headers: { 'Content-Type': 'application/json' } })
      if (url.includes('/chapters/1/2')) return new Response(JSON.stringify(workspace()), { status: 200, headers: { 'Content-Type': 'application/json' } })
      if (url.endsWith('/api/commands/start_chapter')) return new Response(JSON.stringify({ command_receipt: { task_id: body?.task_id }, deduplicated: false }), { status: 200, headers: { 'Content-Type': 'application/json' } })
      throw new Error(`Unexpected request: ${url}`)
    })
    const { wrapper, router } = await mountStartView(fetchImpl as unknown as typeof fetch)
    await wrapper.get('.primary-runtime-action button').trigger('click')
    await flushPromises()
    const start = calls.find((call) => call.url.endsWith('/api/commands/start_chapter'))
    expect(start?.body).toMatchObject({ story_id: 'story-a', timeline_id: 'main', volume: 1, chapter: 2, expected_outline_snapshot_token: 'outline-a' })
    expect(start?.body?.scene).toBeUndefined()
    expect(start?.body).not.toHaveProperty('outline_binding')
    expect(start?.body).not.toHaveProperty('document_sha256')
    expect(router.currentRoute.value.query.task).toEqual(start?.body?.task_id)
  })

  it('refreshes after a stale token without resubmitting', async () => {
    let starts = 0
    const fetchImpl = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/chapters')) return new Response(JSON.stringify(directory()), { status: 200, headers: { 'Content-Type': 'application/json' } })
      if (url.includes('/chapters/1/2')) return new Response(JSON.stringify(workspace()), { status: 200, headers: { 'Content-Type': 'application/json' } })
      if (url.endsWith('/api/commands/start_chapter')) {
        starts += 1
        return new Response(JSON.stringify({ error: { ...contract, code: 'OUTLINE_FORMAL_STALE', message: 'Formal Outline 已变化。', recoverable: true, recommended_action: '刷新' } }), { status: 409, headers: { 'Content-Type': 'application/json' } })
      }
      throw new Error(`Unexpected request: ${url}`)
    })
    const { wrapper } = await mountStartView(fetchImpl as unknown as typeof fetch)
    await wrapper.get('.primary-runtime-action button').trigger('click')
    await flushPromises()
    expect(starts).toBe(1)
    expect(fetchImpl.mock.calls.filter(([input]) => String(input).endsWith('/chapters')).length).toBeGreaterThan(1)
  })

  it('starts the selected scene with the scene coordinate', async () => {
    const bodies: Record<string, unknown>[] = []
    const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/chapters')) return new Response(JSON.stringify(directory()), { status: 200 })
      if (url.includes('/chapters/1/2')) return new Response(JSON.stringify({
        ...workspace(),
        chapter: { volume: 1, chapter: 2, scene: 1 },
        outline: { ...workspace().outline, target: { volume: 1, chapter: 2, scene: 1 } },
      }), { status: 200 })
      if (url.endsWith('/api/commands/start_chapter')) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>
        bodies.push(body)
        return new Response(JSON.stringify({ command_receipt: { task_id: body.task_id }, deduplicated: false }), { status: 200 })
      }
      throw new Error(`Unexpected request: ${url}`)
    })
    const { wrapper } = await mountStartView(fetchImpl as unknown as typeof fetch, '/projects/story-a/main/write?volume=1&chapter=2&scene=1')
    await wrapper.get('.primary-runtime-action button').trigger('click')
    await flushPromises()
    expect(bodies).toHaveLength(1)
    expect(bodies[0]).toMatchObject({ volume: 1, chapter: 2, scene: 1 })
  })

  it('renders a disabled server capability with its stable reason', async () => {
    const disabled = { ...startAction, enabled: false, reason_code: 'OUTLINE_STACK_INCOMPLETE' }
    const fetchImpl = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/chapters')) return new Response(JSON.stringify(directory()), { status: 200 })
      if (url.includes('/chapters/1/2')) return new Response(JSON.stringify({ ...workspace(), available_actions: [disabled] }), { status: 200 })
      throw new Error(`Unexpected request: ${url}`)
    })
    const { wrapper } = await mountStartView(fetchImpl as unknown as typeof fetch)
    expect(wrapper.get('.primary-runtime-action button').attributes()).toHaveProperty('disabled')
    expect(wrapper.get('.primary-runtime-action').text()).toContain('OUTLINE_STACK_INCOMPLETE')
  })

  it('does not submit twice while a start request is pending', async () => {
    let starts = 0
    let resolveStart!: (response: Response) => void
    const pending = new Promise<Response>((resolve) => { resolveStart = resolve })
    const fetchImpl = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/chapters')) return new Response(JSON.stringify(directory()), { status: 200 })
      if (url.includes('/chapters/1/2')) return new Response(JSON.stringify(workspace()), { status: 200 })
      if (url.endsWith('/api/commands/start_chapter')) {
        starts += 1
        return pending
      }
      throw new Error(`Unexpected request: ${url}`)
    })
    const { wrapper } = await mountStartView(fetchImpl as unknown as typeof fetch)
    const first = wrapper.get('.primary-runtime-action button').trigger('click')
    await wrapper.get('.primary-runtime-action button').trigger('click')
    expect(starts).toBe(1)
    resolveStart(new Response(JSON.stringify({ command_receipt: { task_id: 'task-1' }, deduplicated: false }), { status: 200 }))
    await first
    await flushPromises()
  })
})
