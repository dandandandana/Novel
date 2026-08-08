// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import FormalOutlinePanel from '../src/features/outline/FormalOutlinePanel.vue'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

const document = (id: string, level: string, title: string, coordinate: Record<string, number>) => ({
  document_id: id, document_key: `key-${id}`, level, outline_id: level === 'series' ? 'main' : null,
  title, version: '1.0', status: 'active', updated_at: '2026-08-01', coordinate,
  content: { summary: `${title}摘要` }, document_sha256: id.padEnd(64, 'a'),
})

describe('Formal Outline author panel', () => {
  it('renders only the server hierarchy and creates an exact identity-bound Proposal', async () => {
    const formal = {
      schema_version: 'formal-outline-read-v0.1',
      target_scope: { kind: 'story', story_id: 'story-a', timeline_id: 'main' },
      outline_snapshot_token: 'formal-snapshot-a', document_count: 4,
      hierarchy: {
        series: [document('series-a', 'series', '全书总纲', {})],
        volumes: [{ document: document('volume-a', 'volume', '第四卷', { volume: 4 }), chapters: [{
          document: document('chapter-a', 'chapter', '第十八章', { volume: 4, chapter: 18 }),
          scenes: [document('scene-a', 'scene', '场景二', { volume: 4, chapter: 18, scene: 2 })],
        }] }],
        orphan_chapters: [], orphan_scenes: [],
      },
      actions: [{ command: 'create_outline_edit_proposal', label: '作为 Proposal 编辑', description: '', danger_level: 'normal', enabled: true }],
    }
    const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/api/outlines/formal')) return new Response(JSON.stringify(formal), { status: 200, headers: { 'Content-Type': 'application/json' } })
      if (url.endsWith('/api/outline-imports/from-formal')) return new Response(JSON.stringify({
        schema_version: 'outline-import-v0.1', import_id: 'oi-edit-a', target_scope: formal.target_scope,
        state: 'PROPOSAL_READY', source_kind: 'formal_outline', formal_outline_snapshot_token: 'formal-snapshot-a',
        source_upload_id: 'upload-a', source_upload_sha256: 'a'.repeat(64), proposal_sha256: 'b'.repeat(64),
        validation_sha256: null, plan_sha256: null, preview_sha256: null, verification_sha256: null,
        snapshot_token: 'interaction-a', created_at: '2026-08-01', updated_at: '2026-08-01', last_error: null,
        production_effect: 'verified_unchanged', actions: [],
      }), { status: 201, headers: { 'Content-Type': 'application/json' } })
      throw new Error(`Unexpected request: ${url}`)
    })
    const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/projects/:storyId/:timelineId/write', component: FormalOutlinePanel },
      { path: '/projects/:storyId/:timelineId/import/outline/:importId', component: { template: '<div />' } },
    ] })
    await router.push('/projects/story-a/main/write')
    await router.isReady()
    const wrapper = mount(FormalOutlinePanel, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } } })
    await vi.waitFor(() => expect(wrapper.text()).toContain('全书总纲'))

    expect(wrapper.text()).toContain('第四卷')
    expect(wrapper.text()).toContain('第十八章')
    expect(wrapper.text()).toContain('场景二')
    expect(wrapper.findAll('.formal-outline-tree button')).toHaveLength(4)
    await wrapper.get('.formal-outline-header button').trigger('click')
    await flushPromises()

    const post = fetchSpy.mock.calls.find(([input]) => String(input).endsWith('/api/outline-imports/from-formal'))
    const body = JSON.parse(String(post?.[1]?.body))
    expect(body.expected_outline_snapshot_token).toBe('formal-snapshot-a')
    expect(body.target_scope).toEqual(formal.target_scope)
    expect(router.currentRoute.value.fullPath).toBe('/projects/story-a/main/import/outline/oi-edit-a')
  })
})
