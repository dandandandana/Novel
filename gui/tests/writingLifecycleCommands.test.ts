import { describe, expect, it, vi } from 'vitest'
import { useWritingLifecycleCommands } from '../src/features/writing/services/writingLifecycleCommands'
import type {
  ReadOnlyWritingWorkspaceModel,
  WritingWorkspaceResources,
} from '../src/features/writing/model/writingWorkspacePresenter'
import type { WritingClient } from '../src/services/writing-client'
import { GuiApiError } from '../src/services/transport/errors'

const SHA_A = 'a'.repeat(64)
const SHA_B = 'b'.repeat(64)

function resources(overrides: {
  approvalId?: string | null
  approvalReady?: boolean
  progress?: Record<string, unknown>
} = {}): WritingWorkspaceResources {
  return {
    workspace: {
      selected_task_id: 'task-a',
    } as WritingWorkspaceResources['workspace'],
    snapshot: {
      snapshot_token: 'snapshot-a',
      checkpoint: { stage_id: 'writeback' },
      runtime_progress: overrides.progress || {
        phase: 'revision', label: '等待作者处理修订计划', description: '请选择修订项。',
        busy: false, failed: false, known: true,
      },
    } as unknown as WritingWorkspaceResources['snapshot'],
    content: null,
    canonicalContent: null,
    review: null,
    revision: {
      draft_sha256: SHA_A,
      revision_plan_sha256: SHA_B,
    } as WritingWorkspaceResources['revision'],
    approval: {
      draft_sha256: SHA_A,
      approval_id: overrides.approvalId ?? null,
      ready: overrides.approvalReady ?? true,
    } as WritingWorkspaceResources['approval'],
    writeback: null,
  }
}

function model(): ReadOnlyWritingWorkspaceModel {
  return {
    lifecycle: { phase: 'revision', label: '等待作者处理修订计划', description: '', busy: false, failed: false, known: true },
    diff: {
      available: true,
      authorizationPresent: false,
      items: [
        { key: 'fix-1', actionId: 'fix-1', title: '修复连续性', description: '只处理该授权项。' },
        { key: 'fix-2', actionId: 'fix-2', title: '收紧结尾', description: '减少重复。' },
      ],
    },
    actions: [
      { command: 'authorize_revision', label: '授权修订', description: '', statusLabel: '', enabledByServer: true, compatible: true, danger: 'confirm' },
      { command: 'approve_draft', label: '批准正文', description: '', statusLabel: '', enabledByServer: true, compatible: true, danger: 'dangerous' },
      { command: 'retry_task', label: '重试', description: '', statusLabel: '', enabledByServer: true, compatible: true, danger: 'confirm' },
    ],
  } as ReadOnlyWritingWorkspaceModel
}

function receipt(commandId: string) {
  return {
    schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore', command_id: commandId,
    status: 'accepted', replayed: false, snapshot_token: 'snapshot-b', result: {},
  }
}

describe('writing lifecycle command boundary', () => {
  it('authorizes only explicitly selected revision actions with exact draft and plan identities', async () => {
    const authorizeRevision = vi.fn(async (request: { command_id: string }) => receipt(request.command_id))
    const client = {
      authorizeRevision,
      getSnapshot: vi.fn(),
    } as unknown as WritingClient
    const refresh = vi.fn(async () => undefined)
    const lifecycle = useWritingLifecycleCommands(client, refresh)

    lifecycle.bind('story-a', 'main', resources(), model())
    expect(lifecycle.canAuthorize.value).toBe(false)
    lifecycle.toggleAction('fix-2')
    lifecycle.requestRevisionAuthorization()
    await lifecycle.confirmRequestedAction()

    expect(authorizeRevision).toHaveBeenCalledWith({
      command_id: expect.any(String),
      story_id: 'story-a',
      timeline_id: 'main',
      task_id: 'task-a',
      snapshot_token: 'snapshot-a',
      draft_sha256: SHA_A,
      revision_plan_sha256: SHA_B,
      authorized_action_ids: ['fix-2'],
    })
    expect(refresh).toHaveBeenCalledOnce()
  })

  it('approves with only the generated wire fields and safely refreshes after stale rejection', async () => {
    const approveDraft = vi.fn(async () => {
      throw new GuiApiError(409, {
        schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore',
        code: 'APPROVAL_STALE', message: '当前展示稿已经变化。', recoverable: true,
        recommended_action: '重新读取当前任务。', story_id: 'story-a', timeline_id: 'main', task_id: 'task-a',
        production_effect: {}, developer_reference: null,
      }, 'approval failed')
    })
    const client = { approveDraft, getSnapshot: vi.fn() } as unknown as WritingClient
    const refresh = vi.fn(async () => undefined)
    const lifecycle = useWritingLifecycleCommands(client, refresh)

    lifecycle.bind('story-a', 'main', resources(), model())
    lifecycle.requestApproval()
    await lifecycle.confirmRequestedAction()

    expect(approveDraft).toHaveBeenCalledWith({
      command_id: expect.any(String),
      story_id: 'story-a',
      timeline_id: 'main',
      task_id: 'task-a',
      snapshot_token: 'snapshot-a',
      draft_sha256: SHA_A,
    })
    expect(lifecycle.state.status).toBe('stale')
    expect(lifecycle.state.error).toContain('已经变化')
    expect(refresh).toHaveBeenCalledOnce()
  })

  it('does not offer duplicate approval for the same already-approved draft', async () => {
    const approveDraft = vi.fn()
    const lifecycle = useWritingLifecycleCommands(
      { approveDraft } as unknown as WritingClient,
      vi.fn(async () => undefined),
    )
    lifecycle.bind('story-a', 'main', resources({ approvalId: 'approval-a' }), model())

    expect(lifecycle.canApprove.value).toBe(false)
    lifecycle.requestApproval()
    await lifecycle.confirmRequestedAction()
    expect(approveDraft).not.toHaveBeenCalled()
  })
})
