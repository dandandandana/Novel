// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import AddMaterialView from '../src/features/outline/AddMaterialView.vue'
import KnowledgeImportView from '../src/features/knowledge-import/KnowledgeImportView.vue'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

const scope = { kind: 'story', story_id: 'story-a', timeline_id: 'main' }
const action = (command: string, label: string, danger_level = 'normal') => ({ command, label, description: '', danger_level, enabled: true })
const snapshot = {
  schema_version: 'knowledge-import-v0.1', import_id: 'ki-a', scope, state: 'READY_FOR_CONFIRMATION',
  state_label: '等待精确确认', state_description: '版本、冲突和影响预览已生成。',
  source_upload_sha256: 'a'.repeat(64), proposal_sha256: 'b'.repeat(64), validation_sha256: 'c'.repeat(64),
  plan_sha256: 'd'.repeat(64), preview_sha256: 'e'.repeat(64), approval_sha256: null, transaction_id: null,
  verification_sha256: null, snapshot_token: 'snapshot-a', production_effect: 'verified_unchanged',
  created_at: '2026-08-01', updated_at: '2026-08-01', last_error: null, cleanup_eligible: false,
  actions: [action('update_proposal', '保存资料建议'), action('split_proposal_document', '拆分资料'), action('validate_proposal', '重新检查'), action('confirm_reference_import', '加入参考资料')],
}
const proposal = {
  schema_version: 'knowledge-import-v0.1', import_id: 'ki-a', source_upload_sha256: 'a'.repeat(64),
  knowledge_kind_options: [
    { knowledge_kind: 'character_reference', document_type: 'reference', label: '人物参考资料' },
    { knowledge_kind: 'canon_change', document_type: 'canon', label: '正式 Canon 更新' },
  ],
  documents: [{
    proposal_document_id: 'doc-a', title: '人物资料', knowledge_kind: 'character_reference', proposed_document_type: 'reference',
    entity: 'character', metadata: {}, normalized_content: '第一段\n第二段', document_key_intention: 'reference-character-a',
    version_intention: null, semantic_conflict_advisories: [], retrieval_queries: ['人物资料'], included: true,
  }],
}
const validation = { schema_version: 'knowledge-import-v0.1', status: 'passed', errors: [], included_documents: 1, validation_sha256: 'c'.repeat(64) }
const preview = {
  schema_version: 'knowledge-import-v0.1', import_id: 'ki-a', target_scope: scope, source_upload_sha256: 'a'.repeat(64),
  import_plan_sha256: 'd'.repeat(64), preview_sha256: 'e'.repeat(64), structural_conflicts: [], approval_required: true,
  documents: [{
    proposal_document_id: 'doc-a', normalized_document_sha256: 'f'.repeat(64), title: '人物资料', document_type: 'reference',
    resolved_document_key: 'reference-character-a', current_version: null, proposed_version: '1.0', resolved_supersedes: null,
    duplicate_status: 'NONE', duplicate_label: '新增资料', semantic_conflict_advisories: [], retrieval_queries: ['人物资料'], validation_status: 'passed',
    structural_conflicts: [], diff: ['+人物资料'], index_effect: 'target_scope_only', index_effect_label: '仅更新当前作品与时间线的检索索引',
  }],
}

function json(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
}

describe('Knowledge Import interface', () => {
  it('uploads Knowledge through Shared Upload Intake and navigates to the formal proposal route', async () => {
    const fetchSpy = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      if (String(input).endsWith('/api/knowledge-imports')) return json({ import_id: 'ki-uploaded' }, 201)
      throw new Error(`Unexpected request: ${String(input)}`)
    })
    const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/projects/:storyId/:timelineId/import', component: AddMaterialView },
      { path: '/projects/:storyId/:timelineId/import/knowledge/:importId', component: { template: '<div />' } },
      { path: '/projects/:storyId/:timelineId/import/outline/:importId', component: { template: '<div />' } },
    ] })
    await router.push('/projects/story-a/main/import'); await router.isReady()
    const wrapper = mount(AddMaterialView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } } })
    const file = new File(['knowledge'], 'notes.md', { type: 'text/markdown' })
    Object.defineProperty(wrapper.get('#knowledge-file').element, 'files', { value: [file], configurable: true })
    await wrapper.get('#knowledge-file').trigger('change')
    await wrapper.findAll('form')[1].trigger('submit')
    await flushPromises()
    const form = fetchSpy.mock.calls[0][1]?.body as FormData
    expect(form.get('upload_intent')).toBe('knowledge_import')
    expect(form.get('story_id')).toBe('story-a')
    expect(router.currentRoute.value.fullPath).toBe('/projects/story-a/main/import/knowledge/ki-uploaded')
  })

  it('edits only the Proposal and binds confirmation to the exact server preview identities', async () => {
    const posts: Array<{ path: string; body: Record<string, unknown> }> = []
    const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (init?.method === 'POST') {
        const path = new URL(url, 'http://local').pathname
        const body = JSON.parse(String(init.body)) as Record<string, unknown>
        posts.push({ path, body })
        if (path.endsWith('/split')) {
          const source = proposal.documents[0]
          const offset = body.split_offset as number
          proposal.documents = [
            { ...source, normalized_content: source.normalized_content.slice(0, offset) },
            {
              ...source,
              proposal_document_id: 'knowledge-server-split',
              title: `${source.title}（续）`,
              normalized_content: source.normalized_content.slice(offset),
              document_key_intention: 'knowledge-server-split',
            },
          ]
        }
        return json(snapshot, 202)
      }
      if (url.includes('/proposal?')) return json(proposal)
      if (url.includes('/validation?')) return json(validation)
      if (url.includes('/preview?')) return json(preview)
      if (url.includes('/api/knowledge-imports/ki-a?')) return json(snapshot)
      throw new Error(`Unexpected request: ${url}`)
    })
    const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/projects/:storyId/:timelineId/import/knowledge/:importId', component: KnowledgeImportView }] })
    await router.push('/projects/story-a/main/import/knowledge/ki-a'); await router.isReady()
    const wrapper = mount(KnowledgeImportView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } }, attachTo: document.body })
    await vi.waitFor(() => expect(wrapper.findAll('.knowledge-document-card')).toHaveLength(1))

    await wrapper.get('.knowledge-document-tools button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.knowledge-document-card')).toHaveLength(2)
    await wrapper.findAll('.knowledge-document-tools button')[3].trigger('click')
    expect(wrapper.findAll('.knowledge-document-card')[1].attributes('data-excluded')).toBe('true')
    await wrapper.get('.knowledge-proposal-editor>footer button').trigger('click')
    await flushPromises()
    const saved = posts.find(item => item.path.endsWith('/proposal'))
    const savedDocuments = saved?.body.documents as Array<Record<string, unknown>>
    expect(savedDocuments).toHaveLength(2)
    expect(savedDocuments[1].included).toBe(false)

    const confirmationButton = wrapper.findAll('.knowledge-impact-preview>button').at(-1)!
    await confirmationButton.trigger('click')
    await flushPromises()
    const dialog = document.body.querySelector('.confirm-panel') as HTMLElement
    expect(dialog).toBeTruthy()
    ;(dialog.querySelector('.confirm-primary') as HTMLButtonElement).click()
    await flushPromises()
    const confirmed = posts.find(item => item.path.endsWith('/confirm-reference'))
    expect(confirmed?.body.expected_snapshot_token).toBe('snapshot-a')
    expect(confirmed?.body.approved_plan_sha256).toBe('d'.repeat(64))
    expect(confirmed?.body.documents).toEqual([{ proposal_document_id: 'doc-a', normalized_document_sha256: 'f'.repeat(64) }])
    wrapper.unmount()
  })

  it('explains a staged import with no analysis capability and lets the author refresh', async () => {
    const stagedSnapshot = {
      ...snapshot,
      import_id: 'ki-staged',
      state: 'STAGED',
      proposal_sha256: null,
      validation_sha256: null,
      plan_sha256: null,
      preview_sha256: null,
      verification_sha256: null,
      actions: [],
    }
    let reads = 0
    const fetchSpy = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url.includes('/api/knowledge-imports/ki-staged?')) {
        reads += 1
        return json(stagedSnapshot)
      }
      throw new Error(`Unexpected request: ${url}`)
    })
    const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/projects/:storyId/:timelineId/import/knowledge/:importId', component: KnowledgeImportView }] })
    await router.push('/projects/story-a/main/import/knowledge/ki-staged'); await router.isReady()
    const wrapper = mount(KnowledgeImportView, { global: { plugins: [router], provide: { [guiRootKey as symbol]: root } } })
    await vi.waitFor(() => expect(wrapper.find('.knowledge-provider-unavailable').exists()).toBe(true))
    expect(wrapper.find('.knowledge-provider-unavailable').text()).toContain('settings')
    await wrapper.get('.knowledge-provider-unavailable button').trigger('click')
    await flushPromises()
    expect(reads).toBe(2)
    wrapper.unmount()
  })
})
