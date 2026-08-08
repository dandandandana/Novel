import type {
  ExactImportConfirmationRequest,
  KnowledgeDocumentDetailView,
  KnowledgeImportPreviewView,
  KnowledgeEditableProposalView,
  KnowledgeImportSnapshotView,
  KnowledgeImportValidationView,
  KnowledgeImportVerificationView,
  KnowledgeLibraryView,
  KnowledgeRetrievalTestView,
  ProposalAnalysisRequest,
  ScopedCommandRequest,
  SplitKnowledgeProposalDocumentRequest,
  UpdateKnowledgeProposalRequest,
} from '../generated/contracts'
import type { GuiTransport, TransportOptions } from '../transport/fetchTransport'
import { query } from '../transport/fetchTransport'
import type { SharedUploadInput } from '../outline-client'

export class KnowledgeClient {
  constructor(private readonly transport: GuiTransport) {}

  createUpload(input: SharedUploadInput, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    const body = new FormData()
    body.set('command_id', input.commandId)
    body.set('scope_kind', input.scope.kind)
    body.set('story_id', input.scope.story_id)
    body.set('timeline_id', input.scope.timeline_id)
    body.set('upload_intent', 'knowledge_import')
    body.set('file', input.file)
    return this.transport.postForm('/api/knowledge-imports', body, options)
  }

  getLibrary(scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<KnowledgeLibraryView> {
    return this.transport.get(`/api/knowledge/library${this.scopeQuery(scope)}`, options)
  }

  testRetrieval(queryText: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<KnowledgeRetrievalTestView> {
    return this.transport.get(`/api/knowledge/retrieval-test${query({ query: queryText, kind: scope.kind, story_id: scope.story_id, timeline_id: scope.timeline_id })}`, options)
  }

  getDocument(documentId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<KnowledgeDocumentDetailView> {
    return this.transport.get(`/api/knowledge/documents/${encodeURIComponent(documentId)}${this.scopeQuery(scope)}`, options)
  }

  getSnapshot(importId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.transport.get(this.readPath(importId, '', scope), options)
  }

  getProposal(importId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<KnowledgeEditableProposalView> {
    return this.transport.get(this.readPath(importId, '/proposal', scope), options)
  }

  getValidation(importId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<KnowledgeImportValidationView> {
    return this.transport.get(this.readPath(importId, '/validation', scope), options)
  }

  getPreview(importId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<KnowledgeImportPreviewView> {
    return this.transport.get(this.readPath(importId, '/preview', scope), options)
  }

  getResult(importId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<KnowledgeImportVerificationView> {
    return this.transport.get(this.readPath(importId, '/result', scope), options)
  }

  analyze(importId: string, request: ProposalAnalysisRequest, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.command(importId, 'analyze', request, options)
  }

  retry(importId: string, request: ProposalAnalysisRequest, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.command(importId, 'retry', request, options)
  }

  updateProposal(importId: string, request: UpdateKnowledgeProposalRequest, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.command(importId, 'proposal', request, options)
  }

  splitProposalDocument(importId: string, request: SplitKnowledgeProposalDocumentRequest, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.command(importId, 'split', request, options)
  }

  validate(importId: string, request: ScopedCommandRequest, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.command(importId, 'validate', request, options)
  }

  repairStructuralConflicts(importId: string, request: ScopedCommandRequest, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.command(importId, 'repair', request, options)
  }

  confirmReference(importId: string, request: ExactImportConfirmationRequest, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.command(importId, 'confirm-reference', request, options)
  }

  approvePublish(importId: string, request: ExactImportConfirmationRequest, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.command(importId, 'approve', request, options)
  }

  cancel(importId: string, request: ScopedCommandRequest, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.command(importId, 'cancel', request, options)
  }

  private scopeQuery(scope: ScopedCommandRequest['target_scope']): string {
    return query({ kind: scope.kind, story_id: scope.story_id, timeline_id: scope.timeline_id })
  }

  private readPath(importId: string, suffix: string, scope: ScopedCommandRequest['target_scope']): string {
    return `/api/knowledge-imports/${encodeURIComponent(importId)}${suffix}${this.scopeQuery(scope)}`
  }

  private command(importId: string, action: string, request: unknown, options?: TransportOptions): Promise<KnowledgeImportSnapshotView> {
    return this.transport.post(`/api/knowledge-imports/${encodeURIComponent(importId)}/${action}`, request, options)
  }
}
