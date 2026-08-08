// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { nextTick } from 'vue'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ProjectHomeView from '../src/features/project/ProjectHomeView.vue'
import { appearanceControllerKey, createAppearanceController } from '../src/app/preferences/appearance'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

beforeEach(() => localStorage.clear())

async function mountHome(summary: Record<string, unknown> | null) {
  const fetchSpy = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => new Response(JSON.stringify({
    schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore',
    story: { title: '雾港来信', description: '一封迟到十年的信。' },
    timelines: [{ timeline_id: 'main', name: '主时间线' }, { timeline_id: 'branch-b', name: '支线 B' }],
    published_summary: summary,
  }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
  const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
  const appearance = createAppearanceController({
    storage: { getItem: () => null, setItem: () => undefined },
    matchMedia: () => ({ matches: false }), documentElement: document.documentElement,
  })
  appearance.start()
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/projects/:storyId', name: 'project-home', component: ProjectHomeView },
      { path: '/projects/:storyId/:timelineId/write', name: 'write', component: { template: '<div />' } },
      { path: '/projects/:storyId/:timelineId/library', name: 'library', component: { template: '<div />' } },
      { path: '/projects/:storyId/:timelineId/import', name: 'import', component: { template: '<div />' } },
      { path: '/projects/:storyId/:timelineId/developer', name: 'developer', component: { template: '<div />' } },
    ],
  })
  await router.push('/projects/story-a')
  await router.isReady()
  const wrapper = mount(ProjectHomeView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root, [appearanceControllerKey as symbol]: appearance } } })
  await flushPromises()
  return { wrapper, root, appearance, fetchSpy }
}

describe('Project Home Phase 6 view', () => {
  it('renders the five published summary concerns and scoped navigation without querying story databases', async () => {
    const { wrapper, fetchSpy } = await mountHome({
      stale: false, writing_summary: { label: '第 18 章' }, outline_status: { label: '大纲可用' },
      knowledge_status: { label: '42 份正式资料' }, pending_work: { review: 2, approval: 1 },
      recent_formal_writeback: { label: '第 17 章', verified: true },
    })
    expect(wrapper.text()).toContain('第 18 章')
    expect(wrapper.text()).toContain('大纲可用')
    expect(wrapper.text()).toContain('42 份正式资料')
    expect(wrapper.text()).toContain('2 项审阅 · 1 项批准')
    expect(wrapper.text()).toContain('第 17 章')
    expect(wrapper.findAll('.destination-card')).toHaveLength(3)
    expect(wrapper.get('a[href="/projects/story-a/main/write"]')).toBeTruthy()
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(String(fetchSpy.mock.calls[0][0])).toMatch(/\/api\/books\/story-a\/home$/)
  })

  it('shows Developer navigation only when local visibility and server capability are both enabled', async () => {
    const { wrapper, root, appearance } = await mountHome(null)
    expect(wrapper.text()).not.toContain('开发者界面')
    appearance.setDeveloperUiVisible(true)
    await nextTick()
    expect(wrapper.text()).not.toContain('开发者界面')
    root.authority.setDeveloperCapability(true)
    await nextTick()
    expect(wrapper.findAll('.destination-card')).toHaveLength(4)
    expect(wrapper.text()).toContain('开发者界面')
  })
})
