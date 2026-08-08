import { describe, expect, it } from 'vitest'
import type { KnowledgeDocumentDetailView, KnowledgeLibraryView } from '../src/services/generated/contracts'
import { presentKnowledgeDetail, presentKnowledgeLibrary } from '../src/features/knowledge-library/model/knowledgeLibraryPresenter'

const summary = {
  document_id: 'mira-v2', title: '米拉人物设定', type: 'canon', entity: 'character', status: 'canon',
  version: '2.0', updated_at: '2026-08-01', searchable: true, canon_authority: true,
  source: 'knowledge_import', scope: { story_id: 'story-a', timeline_id: 'main' }, supersedes: ['mira-v1'],
}

describe('Knowledge Library Phase 7 presenter', () => {
  it('preserves server authority, logical scope and formal version identity', () => {
    const result = presentKnowledgeLibrary({ documents: [summary] } satisfies KnowledgeLibraryView)
    expect(result[0]).toMatchObject({
      authority: 'canon', authorityLabel: 'Canon · 正式事实', storyId: 'story-a', timelineId: 'main',
      version: '2.0', supersedes: ['mira-v1'], searchable: true,
    })
  })

  it('presents server retrieval evidence without paths or client-side retrieval inference', () => {
    const detail = presentKnowledgeDetail({
      ...summary, content: '当前正式设定', version_history: [summary],
      retrieval_evidence: { indexed: true, scope_verified: true, searchable: true, status: 'canon' },
    } satisfies KnowledgeDocumentDetailView)
    expect(detail.retrieval).toEqual({ indexed: true, scopeVerified: true, searchable: true, status: 'canon' })
    expect(JSON.stringify(detail.retrieval)).not.toMatch(/path|database|sqlite/i)
  })
})
