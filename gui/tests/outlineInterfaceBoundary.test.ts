import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
const proposal=readFileSync(new URL('../src/features/outline/OutlineImportView.vue',import.meta.url),'utf8')
const writing=readFileSync(new URL('../src/features/writing/components/WritingContentWorkspace.vue',import.meta.url),'utf8')
const formal=readFileSync(new URL('../src/features/outline/FormalOutlinePanel.vue',import.meta.url),'utf8')
describe('Outline Interface Phase 8 boundary',()=>{
  it('routes edits through Proposal validation diff and exact confirmation',()=>{
    expect(proposal).toContain("outline.updateProposal")
    expect(proposal).toContain("outline.validate")
    expect(proposal).toContain("outline.confirm")
    expect(proposal).toContain('expected_snapshot_token')
    expect(proposal).toContain('approved_plan_sha256')
    expect(proposal).toContain('normalized_document_sha256')
    expect(formal).toContain("action.command === 'create_outline_edit_proposal'")
  })
  it('contains no direct Outline file or production mutation',()=>{
    expect(`${proposal}\n${writing}\n${formal}`).not.toMatch(/writeFile|filesystem|productionPath|import_outline_documents|plan_outline_import/)
    expect(proposal).not.toContain('structuredClone')
    expect(proposal).toContain('内容已修改，需要保存并重新检查')
  })
})
