// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import KnowledgeLibraryView from '../src/features/knowledge-library/KnowledgeLibraryView.vue'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

const documents = [
  { document_id: 'mira-v2', title: '米拉人物设定', type: 'canon', entity: 'character', status: 'canon', version: '2.0', updated_at: '2026-08-01', searchable: true, canon_authority: true, source: 'knowledge_import', scope: { story_id: 'story-a', timeline_id: 'main' }, supersedes: ['mira-v1'] },
  { document_id: 'harbor-ref', title: '旧港航线记录', type: 'reference', entity: 'world', status: 'active', version: '1.0', updated_at: '2026-07-30', searchable: true, canon_authority: false, source: 'knowledge_import', scope: { story_id: 'story-a', timeline_id: 'main' }, supersedes: [] },
]

async function mountLibrary() {
  const fetchSpy = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/retrieval-test')) {
      return new Response(JSON.stringify({
        query: 'API_RETRIEVAL_SENTINEL',
        scope: { kind: 'story', story_id: 'story-a', timeline_id: 'main' },
        matched_count: 1,
        results: [{ document_id: 'mira-v2', title: '绫虫媺浜虹墿璁惧畾', document_type: 'canon', status: 'canon', score: 0.9, content: 'API_RETRIEVAL_SENTINEL chunk' }],
      }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }
    const body = url.includes('/documents/')
      ? { ...documents.find((item) => url.includes(item.document_id))!, content: '正式资料正文', version_history: documents.slice(0, 1), retrieval_evidence: { indexed: true, scope_verified: true, searchable: true, status: 'canon' } }
      : { documents }
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/projects/:storyId/:timelineId/library', component: KnowledgeLibraryView },
    { path: '/projects/:storyId/:timelineId/import', component: { template: '<div />' } },
  ] })
  await router.push('/projects/story-a/main/library')
  await router.isReady()
  const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
  const wrapper = mount(KnowledgeLibraryView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } } })
  await flushPromises()
  return { wrapper, fetchSpy }
}

describe('Knowledge Library Phase 7 view', () => {
  it('loads only the formal library and selected detail within the logical scope', async () => {
    const { wrapper, fetchSpy } = await mountLibrary()
    expect(wrapper.text()).toContain('米拉人物设定')
    expect(wrapper.text()).toContain('正式资料正文')
    expect(wrapper.text()).toContain('检索证据')
    expect(wrapper.text()).toContain('替代 mira-v1')
    expect(fetchSpy.mock.calls.map(([input]) => String(input))).toEqual([
      expect.stringMatching(/\/api\/knowledge\/library\?kind=story&story_id=story-a&timeline_id=main$/),
      expect.stringMatching(/\/api\/knowledge\/documents\/mira-v2\?kind=story&story_id=story-a&timeline_id=main$/),
    ])
  })

  it('searches and filters the already-published read model without starting an import workflow', async () => {
    const { wrapper, fetchSpy } = await mountLibrary()
    await wrapper.get('#knowledge-search').setValue('航线')
    await flushPromises()
    expect(wrapper.findAll('.knowledge-result-list > button')).toHaveLength(1)
    expect(wrapper.text()).toContain('旧港航线记录')
    await wrapper.get('#authority-filter').setValue('canon')
    await flushPromises()
    expect(wrapper.text()).toContain('没有匹配的正式资料')
    expect(fetchSpy.mock.calls.every(([input]) => !String(input).includes('knowledge-imports'))).toBe(true)
  })

  it('runs a real index retrieval test separately from list filtering', async () => {
    const { wrapper, fetchSpy } = await mountLibrary()
    await wrapper.get('#retrieval-query').setValue('API_RETRIEVAL_SENTINEL')
    await wrapper.get('[aria-label="运行真实召回测试"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.knowledge-retrieval-results').text()).toContain('API_RETRIEVAL_SENTINEL chunk')
    expect(fetchSpy.mock.calls.map(([input]) => String(input)).some((url) => url.includes(
      '/api/knowledge/retrieval-test?query=API_RETRIEVAL_SENTINEL&kind=story&story_id=story-a&timeline_id=main',
    ))).toBe(true)
  })

  it('fails closed for an empty retrieval query without making a request', async () => {
    const { wrapper, fetchSpy } = await mountLibrary()
    const callCount = fetchSpy.mock.calls.length
    await wrapper.get('[aria-label="运行真实召回测试"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('.knowledge-retrieval-error').text()).toContain('请输入要测试召回的内容。')
    expect(fetchSpy.mock.calls).toHaveLength(callCount)
  })
})
