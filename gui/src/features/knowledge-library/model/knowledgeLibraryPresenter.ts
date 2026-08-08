import type {
  KnowledgeDocumentDetailView,
  KnowledgeDocumentSummaryView,
  KnowledgeLibraryView,
} from '../../../services/generated/contracts'

export interface KnowledgeDocumentModel {
  documentId: string
  title: string
  type: string
  entity: string
  status: string
  version: string
  updatedAt: string
  authority: 'canon' | 'reference'
  authorityLabel: string
  searchable: boolean
  source: string
  storyId: string
  timelineId: string
  supersedes: string[]
}

export interface KnowledgeDetailModel extends KnowledgeDocumentModel {
  content: string
  versionHistory: KnowledgeDocumentModel[]
  retrieval: { indexed: boolean; scopeVerified: boolean; searchable: boolean; status: string }
}

export function presentKnowledgeDocument(value: KnowledgeDocumentSummaryView): KnowledgeDocumentModel {
  const scope = value.scope || {}
  return {
    documentId: value.document_id,
    title: value.title || '未命名资料',
    type: value.type || '未分类',
    entity: value.entity || '未指定实体',
    status: value.status || '未标记',
    version: value.version || '—',
    updatedAt: value.updated_at || '未记录',
    authority: value.canon_authority ? 'canon' : 'reference',
    authorityLabel: value.canon_authority ? 'Canon · 正式事实' : 'Reference · 参考材料',
    searchable: Boolean(value.searchable),
    source: value.source || 'repository',
    storyId: String(scope.story_id || ''),
    timelineId: String(scope.timeline_id || ''),
    supersedes: value.supersedes || [],
  }
}

export function presentKnowledgeLibrary(value: KnowledgeLibraryView): KnowledgeDocumentModel[] {
  return value.documents.map(presentKnowledgeDocument)
}

export function presentKnowledgeDetail(value: KnowledgeDocumentDetailView): KnowledgeDetailModel {
  const evidence = value.retrieval_evidence || {}
  return {
    ...presentKnowledgeDocument(value),
    content: value.content,
    versionHistory: value.version_history.map(presentKnowledgeDocument),
    retrieval: {
      indexed: evidence.indexed === true,
      scopeVerified: evidence.scope_verified === true,
      searchable: evidence.searchable === true,
      status: typeof evidence.status === 'string' ? evidence.status : '未记录',
    },
  }
}
