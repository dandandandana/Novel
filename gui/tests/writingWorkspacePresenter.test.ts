import { describe, expect, it } from 'vitest'
import type {
  ApprovalView,
  ChapterDirectoryView,
  ChapterWorkspaceView,
  ContentView,
  ReviewView,
  RevisionView,
  TaskSnapshotView,
  WritebackView,
} from '../src/services/generated/contracts'
import {
  presentChapterDirectory,
  presentWritingWorkspace,
} from '../src/features/writing/model/writingWorkspacePresenter'

const contract = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }

const directory: ChapterDirectoryView = {
  ...contract,
  story_id: 'story-a',
  timeline_id: 'main',
  chapters: [{
    volume: 4,
    chapter: 18,
    scenes: [2, 1, 2],
    display_status: '等待你的批准',
    working_status: 'awaiting_approval',
  }],
}

const workspace: ChapterWorkspaceView = {
  ...contract,
  story: { title: '雾港来信' },
  timeline: { name: '主时间线' },
  chapter: { volume: 4, chapter: 18, scene: 2 },
  canonical_status: 'committed',
  working_status: 'awaiting_approval',
  display_status: '等待你的批准',
  active_task_id: 'task-a',
  selected_task_id: 'task-a',
  task_history: [{ task_id: 'task-a', is_active: true, updated_at: '2026-08-01T10:00:00Z' }],
  outline: { status: 'available' },
  canonical: {},
  draft: { producer: 'author' },
  review: { available: true },
  revision: { available: true },
  approval: { available: false, awaiting: true },
  available_actions: [{
    ...contract,
    command: 'future_force_write',
    enabled: true,
    label: 'Future write',
    description: 'Must not execute',
    danger: 'future',
    required_fields: [],
    reason_code: null,
  }],
  snapshot_token: 'snapshot-a',
  production_effect: { message: '正式资料没有被本任务修改。' },
  developer_available: true,
}

const snapshot: TaskSnapshotView = {
  ...contract,
  story_id: 'story-a',
  timeline_id: 'main',
  task_id: 'task-a',
  active_task_id: 'task-a',
  runtime_state: 'AWAITING_USER_APPROVAL',
  checkpoint: null,
  artifacts: {},
  active_draft: { artifact_id: 'draft-a', producer: 'author' },
  runtime_capabilities: [],
  runtime_progress: { phase: 'approval', label: '正文已通过审阅，等待批准', description: '等待精确批准。', busy: false, failed: false, known: true },
  snapshot_token: 'snapshot-a',
  production_effect: {},
  updated_at: '2026-08-01T10:00:00Z',
}

const content: ContentView = {
  schema_version: 'gui-content-v1.0',
  task_id: 'task-a',
  artifact_id: 'draft-a',
  artifact_type: 'author_edited_draft',
  sha256: 'a'.repeat(64),
  content: '潮声越过旧码头。',
}

const review: ReviewView = {
  ...contract,
  task_id: 'task-a',
  audit: { result: 'release_allowed', issue_count: 1, issues: [{ issue_id: 'i-1', title: '连续性', description: '已核对。', severity: 'info' }] },
  content_ref: 'artifact:task-a:audit-a',
}

const revision: RevisionView = {
  ...contract,
  task_id: 'task-a',
  draft_sha256: 'a'.repeat(64),
  revision_plan_sha256: 'b'.repeat(64),
  actions: [{ action_id: 'r-1', title: '收紧结尾', description: '减少重复句。' }],
  authorization: null,
}

const approval: ApprovalView = {
  ...contract,
  task_id: 'task-a',
  revised_draft_sha256: 'a'.repeat(64),
  draft_artifact_id: 'draft-a',
  draft_sha256: 'a'.repeat(64),
  producer: 'author',
  approval_id: null,
  ready: true,
}

const writeback: WritebackView = {
  ...contract,
  task_id: 'task-a',
  preview: null,
  state_delta: null,
  production_effect: { status: 'verified_unchanged', message: '正式资料未被修改。' },
}

describe('read-only writing presenter', () => {
  it('preserves chapter and scene coordinates from the server directory', () => {
    expect(presentChapterDirectory(directory)).toEqual([expect.objectContaining({ volume: 4, chapter: 18, scenes: [1, 2] })])
  })

  it('presents draft, audit, diff, and approval without exposing raw Runtime state', () => {
    const model = presentWritingWorkspace({ workspace, snapshot, content, canonicalContent: null, review, revision, approval, writeback })
    expect(model.prose).toEqual({ available: true, content: '潮声越过旧码头。', producerLabel: '作者修改稿' })
    expect(model.review.issueCount).toBe(1)
    expect(model.diff.items[0].title).toBe('收紧结尾')
    expect(model.approval.ready).toBe(true)
    expect(model).not.toHaveProperty('runtimeState')
    expect(model.lifecycle.label).toBe('正文已通过审阅，等待批准')
  })

  it('fails closed when a future action danger value is received', () => {
    const model = presentWritingWorkspace({ workspace, snapshot, content, canonicalContent: null, review, revision, approval, writeback })
    expect(model.actions).toEqual([expect.objectContaining({
      label: '需要新版客户端支持',
      compatible: false,
      enabledByServer: true,
      statusLabel: '不兼容',
    })])
  })

  it('presents stale Outline binding recovery without exposing Runtime internals', () => {
    const model = presentWritingWorkspace({
      workspace,
      snapshot: {
        ...snapshot,
        runtime_state: 'FAILED',
        runtime_progress: {
          phase: 'outline_stale',
          label: 'Formal Outline 绑定已失效',
          description: '请刷新 Formal Outline，确认最新内容后重新生成。',
          busy: false,
          failed: true,
          known: true,
          reason_code: 'OUTLINE_BINDING_STALE',
          recovery: {
            kind: 'outline_binding_stale',
            reason_code: 'OUTLINE_BINDING_STALE',
            message: '当前任务绑定的 Formal Outline 已失效。',
            instruction: '请刷新 Formal Outline，确认最新内容后重新生成。',
            target: 'formal_outline',
            can_retry: false,
          },
        },
      },
      content,
      canonicalContent: null,
      review,
      revision,
      approval,
      writeback,
    })
    expect(model.lifecycle.reasonCode).toBe('OUTLINE_BINDING_STALE')
    expect(model.lifecycle.recovery).toMatchObject({ target: 'formal_outline', canRetry: false })
    expect(model.lifecycle.description).toContain('重新生成')
  })
})
