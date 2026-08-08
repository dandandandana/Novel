import type {
  CreateOutlineEditProposalRequest,
  ExactImportConfirmationRequest,
  FormalOutlineReadView,
  JsonObject,
  OutlineEditableProposalView,
  OutlineImportSnapshotView,
  ProposalAnalysisRequest,
  ProposalProviderConfigRequest,
  ScopedCommandRequest,
  UpdateOutlineProposalRequest,
} from '../generated/contracts'
import type { GuiTransport, TransportOptions } from '../transport/fetchTransport'
import { query } from '../transport/fetchTransport'

export interface ProposalProviderStatus {
  provider: string
  base_url: string
  models: Record<string, string>
  model?: string | null
  timeout_seconds: number | null
  configured: boolean
  api_key_configured?: boolean
  persistence?: boolean
  reason_code: string | null
}

export interface ProposalProviderActionResult {
  ok: boolean
  applied?: boolean
  configured?: boolean
  message?: string
  code?: string | null
  persistence?: boolean
  status?: ProposalProviderStatus
  [key: string]: unknown
}

export interface SharedUploadInput {
  commandId: string
  scope: { kind: string; story_id: string; timeline_id: string }
  file: File
}

export class OutlineClient {
  constructor(private readonly transport: GuiTransport) {}

  createUpload(input: SharedUploadInput, options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    const body = new FormData()
    body.set('command_id', input.commandId)
    body.set('scope_kind', input.scope.kind)
    body.set('story_id', input.scope.story_id)
    body.set('timeline_id', input.scope.timeline_id)
    body.set('upload_intent', 'outline_import')
    body.set('file', input.file)
    return this.transport.postForm('/api/outline-imports', body, options)
  }

  getFormalOutline(scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<FormalOutlineReadView> {
    return this.transport.get(`/api/outlines/formal${query({ kind: scope.kind, story_id: scope.story_id, timeline_id: scope.timeline_id })}`, options)
  }

  createEditProposal(request: CreateOutlineEditProposalRequest, options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    return this.transport.post('/api/outline-imports/from-formal', request, options)
  }

  getSnapshot(importId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    return this.transport.get(this.readPath(importId, '', scope), options)
  }

  getProposal(importId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<OutlineEditableProposalView> {
    return this.transport.get(this.readPath(importId, '/proposal', scope), options)
  }

  getPreview(importId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<JsonObject> {
    return this.transport.get(this.readPath(importId, '/preview', scope), options)
  }

  getResult(importId: string, scope: ScopedCommandRequest['target_scope'], options?: TransportOptions): Promise<JsonObject> {
    return this.transport.get(this.readPath(importId, '/result', scope), options)
  }

  analyze(importId: string, request: ProposalAnalysisRequest, options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    return this.command(importId, 'analyze', request, options)
  }

  retry(importId: string, request: ProposalAnalysisRequest, options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    return this.command(importId, 'retry', request, options)
  }

  updateProposal(importId: string, request: UpdateOutlineProposalRequest, options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    return this.command(importId, 'proposal', request, options)
  }

  validate(importId: string, request: ScopedCommandRequest, options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    return this.command(importId, 'validate', request, options)
  }

  confirm(importId: string, request: ExactImportConfirmationRequest, options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    return this.command(importId, 'confirm', request, options)
  }

  cancel(importId: string, request: ScopedCommandRequest, options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    return this.command(importId, 'cancel', request, options)
  }

  getProviderStatus(options?: TransportOptions): Promise<ProposalProviderStatus> {
    return this.transport.get('/api/proposal-provider', options)
  }

  testProviderConnection(request: ProposalProviderConfigRequest, options?: TransportOptions): Promise<ProposalProviderActionResult> {
    return this.transport.post('/api/proposal-provider/test', request, options)
  }

  configureProvider(request: ProposalProviderConfigRequest, options?: TransportOptions): Promise<ProposalProviderActionResult> {
    return this.transport.post('/api/proposal-provider/configure', request, options)
  }

  private readPath(importId: string, suffix: string, scope: ScopedCommandRequest['target_scope']): string {
    return `/api/outline-imports/${encodeURIComponent(importId)}${suffix}${query({ kind: scope.kind, story_id: scope.story_id, timeline_id: scope.timeline_id })}`
  }

  private command(importId: string, action: string, request: unknown, options?: TransportOptions): Promise<OutlineImportSnapshotView> {
    return this.transport.post(`/api/outline-imports/${encodeURIComponent(importId)}/${action}`, request, options)
  }
}
