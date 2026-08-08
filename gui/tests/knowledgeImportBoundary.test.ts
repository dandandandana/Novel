import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const view = readFileSync(new URL('../src/features/knowledge-import/KnowledgeImportView.vue', import.meta.url), 'utf8')

describe('Knowledge Import authority boundary', () => {
  it('uses server actions and exact identities without direct Production mutation vocabulary', () => {
    expect(view).toContain("action('analyze_import')")
    expect(view).toContain('expected_snapshot_token')
    expect(view).toContain('approved_plan_sha256')
    expect(view).toContain('normalized_document_sha256')
    expect(view).not.toMatch(/writeFile|resolved_destination|approve_latest|publish_latest|force index|force writeback/i)
  })
})
