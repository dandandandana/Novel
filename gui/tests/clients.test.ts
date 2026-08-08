import { describe, expect, it } from 'vitest'
import type { ApproveDraftRequest, CreateOutlineEditProposalRequest, CreateProjectRequest, SubmitAuthorEditRequest } from '../src/services/generated/contracts'
import type { GuiTransport, TransportOptions } from '../src/services/transport/fetchTransport'
import { ProjectClient } from '../src/services/project-client'
import { WritingClient } from '../src/services/writing-client'
import { KnowledgeClient } from '../src/services/knowledge-client'
import { OutlineClient } from '../src/services/outline-client'
import { DeveloperClient } from '../src/services/developer-client'

class RecordingTransport implements GuiTransport {
  calls: Array<{ method: string; path: string; body?: unknown }> = []

  async get<T>(path: string, _options?: TransportOptions): Promise<T> {
    this.calls.push({ method: 'GET', path })
    return {} as T
  }

  async post<T>(path: string, body: unknown, _options?: TransportOptions): Promise<T> {
    this.calls.push({ method: 'POST', path, body })
    return {} as T
  }

  async postForm<T>(path: string, body: FormData, _options?: TransportOptions): Promise<T> {
    this.calls.push({ method: 'POST_FORM', path, body })
    return {} as T
  }
}

describe('typed writing client', () => {
  it('sends the generated approval contract without artifact topology reconstruction', async () => {
    const transport = new RecordingTransport()
    const client = new WritingClient(transport)
    const request: ApproveDraftRequest = {
      command_id: 'approve-1',
      story_id: 'story-a',
      timeline_id: 'main',
      task_id: 'task-a',
      snapshot_token: 'snapshot-a',
      draft_sha256: 'a'.repeat(64),
    }
    await client.approveDraft(request)
    expect(transport.calls).toEqual([
      { method: 'POST', path: '/api/commands/approve_draft', body: request },
    ])
    expect(Object.keys(transport.calls[0].body as object).sort()).toEqual(Object.keys(request).sort())
  })

  it('encodes every logical path segment', async () => {
    const transport = new RecordingTransport()
    const client = new WritingClient(transport)
    await client.getSnapshot('story a', 'main/branch', 'task#a')
    expect(transport.calls[0].path).toBe('/api/books/story%20a/timelines/main%2Fbranch/tasks/task%23a/snapshot')
  })

  it('preserves scene scope in the read-only chapter workspace query', async () => {
    const transport = new RecordingTransport()
    const client = new WritingClient(transport)
    await client.getWorkspace('story-a', 'main', 4, 18, { scene: 2, selectedTaskId: 'task-a' })
    expect(transport.calls[0].path).toBe('/api/books/story-a/timelines/main/chapters/4/18?scene=2&selected_task_id=task-a')
  })

  it('uses the scoped author-edit route while preserving the generated wire fields', async () => {
    const transport = new RecordingTransport()
    const client = new WritingClient(transport)
    const request: SubmitAuthorEditRequest = {
      command_id: 'edit-1', story_id: 'story-a', timeline_id: 'main', task_id: 'task-a',
      expected_snapshot_token: 'snapshot-a', base_artifact_id: 'draft-a',
      base_draft_sha256: 'a'.repeat(64), edited_content: '作者正文',
    }
    await client.submitAuthorEdit(request)
    expect(transport.calls).toEqual([{
      method: 'POST',
      path: '/api/books/story-a/timelines/main/tasks/task-a/author-edits',
      body: {
        command_id: request.command_id,
        expected_snapshot_token: request.expected_snapshot_token,
        base_artifact_id: request.base_artifact_id,
        base_draft_sha256: request.base_draft_sha256,
        edited_content: request.edited_content,
      },
    }])
  })
})

describe('typed developer client', () => {
  it('keeps overview, module, and large artifact reads separate and encoded', async () => {
    const transport = new RecordingTransport(), client = new DeveloperClient(transport)
    await client.getCapability()
    await client.getOverview('story a', 'main/branch')
    await client.getModule('story a', 'main/branch', 'task/a', 'rag index')
    await client.getArtifact('story a', 'main/branch', 'task/a', 'artifact#a')
    expect(transport.calls.map(call => call.path)).toEqual([
      '/api/developer/capability',
      '/api/books/story%20a/timelines/main%2Fbranch/developer',
      '/api/books/story%20a/timelines/main%2Fbranch/tasks/task%2Fa/developer/modules/rag%20index',
      '/api/books/story%20a/timelines/main%2Fbranch/tasks/task%2Fa/developer/artifacts/artifact%23a',
    ])
  })
})

describe('typed project client', () => {
  it('uses the generated create contract and receipt-scoped retry route', async () => {
    const transport = new RecordingTransport()
    const client = new ProjectClient(transport)
    const request: CreateProjectRequest = {
      command_id: 'create-project-1',
      project: { title: '雾港来信', story_id: 'story-a', initial_timeline_id: 'main' },
    }
    await client.createProject(request)
    await client.retryInitialization('init/a')
    expect(transport.calls).toEqual([
      { method: 'POST', path: '/api/projects', body: request },
      { method: 'POST', path: '/api/project-initializations/init%2Fa/retry', body: {} },
    ])
  })
})

describe('typed knowledge library client', () => {
  it('uses read-only routes with encoded logical scope and document identity', async () => {
    const transport = new RecordingTransport()
    const client = new KnowledgeClient(transport)
    const scope = { kind: 'story', story_id: 'story a', timeline_id: 'main/branch' }
    await client.getLibrary(scope)
    await client.getDocument('doc/a', scope)
    expect(transport.calls).toEqual([
      { method: 'GET', path: '/api/knowledge/library?kind=story&story_id=story+a&timeline_id=main%2Fbranch' },
      { method: 'GET', path: '/api/knowledge/documents/doc%2Fa?kind=story&story_id=story+a&timeline_id=main%2Fbranch' },
    ])
  })

  it('uses typed Knowledge interaction read models and exact confirmation contracts', async () => {
    const transport = new RecordingTransport()
    const client = new KnowledgeClient(transport)
    const targetScope = { kind: 'story', story_id: 'story a', timeline_id: 'main/branch' }
    await client.getSnapshot('ki/a', targetScope)
    await client.getProposal('ki/a', targetScope)
    await client.getValidation('ki/a', targetScope)
    await client.getPreview('ki/a', targetScope)
    await client.getResult('ki/a', targetScope)
    const request = {
      command_id: 'confirm-knowledge-1', target_scope: targetScope,
      expected_snapshot_token: 'snapshot-a', approved_plan_sha256: 'a'.repeat(64),
      documents: [{ proposal_document_id: 'doc-a', normalized_document_sha256: 'b'.repeat(64) }],
    }
    await client.approvePublish('ki/a', request)
    expect(transport.calls.map(call => call.path)).toEqual([
      '/api/knowledge-imports/ki%2Fa?kind=story&story_id=story+a&timeline_id=main%2Fbranch',
      '/api/knowledge-imports/ki%2Fa/proposal?kind=story&story_id=story+a&timeline_id=main%2Fbranch',
      '/api/knowledge-imports/ki%2Fa/validation?kind=story&story_id=story+a&timeline_id=main%2Fbranch',
      '/api/knowledge-imports/ki%2Fa/preview?kind=story&story_id=story+a&timeline_id=main%2Fbranch',
      '/api/knowledge-imports/ki%2Fa/result?kind=story&story_id=story+a&timeline_id=main%2Fbranch',
      '/api/knowledge-imports/ki%2Fa/approve',
    ])
    expect(transport.calls.at(-1)?.body).toEqual(request)
  })
})

describe('typed outline proposal client', () => {
  it('reads server-built hierarchy and binds edit creation to its exact identity', async () => {
    const transport = new RecordingTransport(), client = new OutlineClient(transport)
    const request: CreateOutlineEditProposalRequest = {
      command_id: 'edit-outline-1',
      target_scope: { kind: 'story', story_id: 'story a', timeline_id: 'main/branch' },
      expected_outline_snapshot_token: 'formal-snapshot-a',
    }
    await client.getFormalOutline(request.target_scope)
    await client.createEditProposal(request)
    expect(transport.calls).toEqual([
      { method: 'GET', path: '/api/outlines/formal?kind=story&story_id=story+a&timeline_id=main%2Fbranch' },
      { method: 'POST', path: '/api/outline-imports/from-formal', body: request },
    ])
  })

  it('preserves exact confirmation identities on the formal Outline route', async () => {
    const transport = new RecordingTransport(), client = new OutlineClient(transport)
    const request = { command_id:'confirm-1',target_scope:{kind:'story',story_id:'story-a',timeline_id:'main'},expected_snapshot_token:'snapshot-a',approved_plan_sha256:'a'.repeat(64),documents:[{proposal_document_id:'chapter-1',normalized_document_sha256:'b'.repeat(64)}] }
    await client.confirm('outline/a', request)
    expect(transport.calls).toEqual([{method:'POST',path:'/api/outline-imports/outline%2Fa/confirm',body:request}])
  })

  it('uses the explicit session-only Proposal provider routes', async () => {
    const transport = new RecordingTransport(), client = new OutlineClient(transport)
    const request = { api_key: 'secret-test-key', model: 'deepseek-v4-flash', timeout_seconds: 30 }
    await client.testProviderConnection(request)
    await client.configureProvider(request)
    expect(transport.calls).toEqual([
      { method: 'POST', path: '/api/proposal-provider/test', body: request },
      { method: 'POST', path: '/api/proposal-provider/configure', body: request },
    ])
  })
})
