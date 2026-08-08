// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import WritingWorkspaceView from '../src/features/writing/WritingWorkspaceView.vue'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

const contract = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }

function readResponse(url: string, workspace: Record<string, unknown> | null) {
  if (url.endsWith('/chapters')) return { ...contract, story_id: 'story-a', timeline_id: 'main', chapters: [{ volume: 1, chapter: 1, scenes: [], display_status: '等待作者处理', working_status: 'stopped' }] }
  if (url.includes('/chapters/1/1')) return {
    ...contract, story: { title: '雾港来信' }, timeline: { name: '主时间线' }, chapter: { volume: 1, chapter: 1 },
    canonical_status: 'none', working_status: 'stopped', display_status: '等待作者处理', active_task_id: 'task-a', selected_task_id: 'task-a',
    task_history: [{ task_id: 'task-a', is_active: true }], outline: { status: 'available' }, draft: { producer: 'generator' },
    review: { available: false }, revision: { available: false }, approval: { available: false, awaiting: false },
    available_actions: [{ ...contract, command: 'submit_author_edit', enabled: true, label: '提交作者修改', description: '', danger: 'confirm', required_fields: [], reason_code: null }],
    snapshot_token: 'snapshot-a', production_effect: { message: '未修改正式资料。' }, developer_available: false,
  }
  if (url.endsWith('/snapshot')) return {
    ...contract, story_id: 'story-a', timeline_id: 'main', task_id: 'task-a', active_task_id: 'task-a', runtime_state: 'STOP_BEFORE_REVISION',
    checkpoint: null, artifacts: {}, active_draft: { artifact_id: 'draft-a', sha256: 'a'.repeat(64), producer: 'generator' },
    runtime_capabilities: [], snapshot_token: 'snapshot-a', production_effect: {}, updated_at: null,
    runtime_progress: { phase: 'revision', label: '等待作者处理修订计划', description: '等待作者操作。', busy: false, failed: false, known: true },
  }
  if (url.includes('/content/draft-a')) return { schema_version: 'gui-content-v1.0', task_id: 'task-a', artifact_id: 'draft-a', artifact_type: 'rendered_draft', sha256: 'a'.repeat(64), content: '原始正文。' }
  if (url.endsWith('/approval')) return { ...contract, task_id: 'task-a', revised_draft_sha256: null, draft_artifact_id: 'draft-a', draft_sha256: 'a'.repeat(64), producer: 'generator', approval_id: null, ready: false }
  if (url.endsWith('/writeback')) return { ...contract, task_id: 'task-a', preview: null, state_delta: null, production_effect: { status: 'verified_unchanged', message: '正式资料未被修改。' } }
  if (url.endsWith('/editor-workspace')) return { workspace }
  throw new Error(`Unexpected read: ${url}`)
}

async function mountEditor() {
  let workspace: Record<string, unknown> | null = null
  const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method || 'GET'
    if (method === 'POST' && url.endsWith('/editor-workspace/autosave')) {
      const body = JSON.parse(String(init?.body))
      workspace = {
        schema_version: 'editor-workspace-draft-v1.0', story_id: 'story-a', timeline_id: 'main', task_id: 'task-a',
        base_artifact_id: body.base_artifact_id, base_sha256: body.base_sha256,
        workspace_revision: Number(workspace?.workspace_revision || 0) + 1, editor_content: body.editor_content,
        updated_at: new Date().toISOString(), stale_base: false, submitted: false, submission_receipt: null,
        runtime_artifact: false, audited: false, approved: false, indexed: false, production_effect: false,
      }
      return new Response(JSON.stringify({ workspace }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }
    if (method === 'POST' && url.endsWith('/author-edits')) {
      workspace = { ...workspace!, submitted: true, submission_receipt: { command_id: 'submit-a' } }
      return new Response(JSON.stringify({ command_receipt: { command_id: 'submit-a', dispatch_state: 'resolved' }, deduplicated: false }), { status: 202, headers: { 'Content-Type': 'application/json' } })
    }
    return new Response(JSON.stringify(readResponse(url, workspace)), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/projects/:storyId/:timelineId/write', component: WritingWorkspaceView }] })
  await router.push('/projects/story-a/main/write')
  await router.isReady()
  const wrapper = mount(WritingWorkspaceView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } } })
  await vi.waitFor(() => expect(wrapper.text()).toContain('原始正文。'))
  await flushPromises()
  return { wrapper, fetchSpy }
}

describe('Phase 4 author editor workspace', () => {
  it('autosaves without submitting and submits only after the explicit action', async () => {
    const { wrapper, fetchSpy } = await mountEditor()
    await wrapper.get('.author-edit-boundary button').trigger('click')
    await flushPromises()
    expect(wrapper.find('textarea[aria-label="作者正文编辑器"]').exists()).toBe(true)
    expect(fetchSpy.mock.calls.filter(([input]) => String(input).endsWith('/editor-workspace/autosave'))).toHaveLength(1)
    expect(fetchSpy.mock.calls.filter(([input]) => String(input).endsWith('/author-edits'))).toHaveLength(0)

    await wrapper.get('textarea').setValue('作者修改后的正文。')
    await new Promise((resolve) => setTimeout(resolve, 900))
    await flushPromises()
    expect(wrapper.text()).toContain('已自动保存')
    expect(fetchSpy.mock.calls.filter(([input]) => String(input).endsWith('/author-edits'))).toHaveLength(0)

    await wrapper.get('.author-submit').trigger('click')
    await flushPromises()
    expect(fetchSpy.mock.calls.filter(([input]) => String(input).endsWith('/author-edits'))).toHaveLength(1)
  })
})
