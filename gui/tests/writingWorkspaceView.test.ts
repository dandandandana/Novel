// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import WritingWorkspaceView from '../src/features/writing/WritingWorkspaceView.vue'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

const contract = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }

function responseFor(url: string) {
  if (url.endsWith('/chapters')) return { ...contract, story_id: 'story-a', timeline_id: 'main', chapters: [{ volume: 1, chapter: 2, scenes: [1], display_status: '等待你的批准', working_status: 'awaiting_approval' }] }
  if (url.includes('/chapters/1/2')) return {
    ...contract,
    story: { title: '雾港来信' }, timeline: { name: '主时间线' }, chapter: { volume: 1, chapter: 2, scene: 1 },
    canonical_status: 'none', working_status: 'awaiting_approval', display_status: '等待你的批准',
    active_task_id: 'task-a', selected_task_id: 'task-a', task_history: [{ task_id: 'task-a', is_active: true }],
    outline: { status: 'available' }, draft: { producer: 'generator' }, review: { available: true }, revision: { available: true },
    approval: { available: false, awaiting: true },
    available_actions: [{ ...contract, command: 'future_command', enabled: true, label: 'Future', description: '', danger: 'future', required_fields: [], reason_code: null }],
    snapshot_token: 'snapshot-a', production_effect: { message: '正式资料没有被本任务修改。' }, developer_available: false,
  }
  if (url.endsWith('/snapshot')) return {
    ...contract, story_id: 'story-a', timeline_id: 'main', task_id: 'task-a', active_task_id: 'task-a', runtime_state: 'AWAITING_USER_APPROVAL',
    checkpoint: null, artifacts: {}, active_draft: { artifact_id: 'draft-a', producer: 'generator' }, runtime_capabilities: [],
    runtime_progress: { phase: 'approval', label: '正文已通过审阅，等待批准', description: '等待精确批准。', busy: false, failed: false, known: true },
    snapshot_token: 'snapshot-a', production_effect: {}, updated_at: null,
  }
  if (url.endsWith('/editor-workspace')) return { workspace: null }
  if (url.includes('/content/draft-a')) return { schema_version: 'gui-content-v1.0', task_id: 'task-a', artifact_id: 'draft-a', artifact_type: 'rendered_draft', sha256: 'a'.repeat(64), content: '雨落在雾港的旧钟楼上。' }
  if (url.endsWith('/review')) return { ...contract, task_id: 'task-a', audit: { result: 'release_allowed', issue_count: 0, issues: [] }, content_ref: null }
  if (url.endsWith('/revision')) return { ...contract, task_id: 'task-a', draft_sha256: null, revision_plan_sha256: null, actions: [], authorization: null }
  if (url.endsWith('/approval')) return { ...contract, task_id: 'task-a', revised_draft_sha256: null, draft_artifact_id: 'draft-a', draft_sha256: 'a'.repeat(64), producer: 'generator', approval_id: null, ready: true }
  if (url.endsWith('/writeback')) return { ...contract, task_id: 'task-a', preview: null, state_delta: null, production_effect: { status: 'verified_unchanged', message: '正式资料未被修改。' } }
  if (url.includes('/api/outlines/formal')) return {
    schema_version: 'formal-outline-read-v0.1', target_scope: { kind: 'story', story_id: 'story-a', timeline_id: 'main' },
    outline_snapshot_token: 'formal-a', hierarchy: { series: [], volumes: [], orphan_chapters: [], orphan_scenes: [] },
    document_count: 0, actions: [],
  }
  throw new Error(`Unexpected request: ${url}`)
}

async function mountWorkspace() {
  const fetchSpy = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    return new Response(JSON.stringify(responseFor(url)), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/projects/:storyId/:timelineId/write', component: WritingWorkspaceView }],
  })
  await router.push('/projects/story-a/main/write')
  await router.isReady()
  const wrapper = mount(WritingWorkspaceView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } } })
  await vi.waitFor(() => expect(wrapper.text()).toContain('雨落在雾港的旧钟楼上。'))
  await flushPromises()
  return { wrapper, router, fetchSpy }
}

describe('read-only Writing Workspace vertical slice', () => {
  it('recovers directory, snapshot, draft, review, revision, and approval from server reads', async () => {
    const { wrapper, router, fetchSpy } = await mountWorkspace()
    const requests = fetchSpy.mock.calls.map(([input]) => String(input))
    expect(requests.some((url) => url.endsWith('/chapters'))).toBe(true)
    expect(requests.some((url) => url.endsWith('/snapshot'))).toBe(true)
    expect(requests.some((url) => url.includes('/content/draft-a'))).toBe(true)
    expect(wrapper.text()).toContain('场景 1')
    expect(wrapper.text()).toContain('生成稿')
    expect(wrapper.text()).toContain('正文已通过审阅，等待批准')
    expect(router.currentRoute.value.query).toMatchObject({ volume: '1', chapter: '2', task: 'task-a' })
    expect(router.currentRoute.value.query.scene).toBeUndefined()
  })

  it('renders future actions as non-interactive compatibility notices', async () => {
    const { wrapper } = await mountWorkspace()
    expect(wrapper.find('.capability-list').text()).toContain('需要新版客户端支持')
    expect(wrapper.find('.capability-list').text()).toContain('不兼容')
    expect(wrapper.findAll('.capability-list button')).toHaveLength(0)
  })

  it('keeps all four fixed workspace tabs and exposes an explicit edit entry', async () => {
    const { wrapper } = await mountWorkspace()
    expect(wrapper.findAll('[role="tab"]')).toHaveLength(4)
    expect(wrapper.find('.author-edit-boundary button').text()).toContain('开始作者编辑')
    expect(wrapper.find('.author-edit-boundary button').attributes('disabled')).toBeUndefined()
  })

  it('supports roving keyboard focus across the fixed workspace tabs', async () => {
    const { wrapper } = await mountWorkspace()
    const tabs = wrapper.findAll('[role="tab"]')
    expect(tabs[0].attributes('tabindex')).toBe('0')
    await tabs[0].trigger('keydown', { key: 'ArrowRight' })
    await nextTick()
    expect(tabs[1].attributes('aria-selected')).toBe('true')
    expect(tabs[1].attributes('tabindex')).toBe('0')
  })
})
