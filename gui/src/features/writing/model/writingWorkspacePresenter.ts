import type {
  ActionCapability,
  ApprovalView,
  ChapterDirectoryView,
  ChapterWorkspaceView,
  ContentView,
  ReviewView,
  RevisionView,
  TaskSnapshotView,
  WritebackView,
} from '../../../services/generated/contracts'
import { safeRuntimeAction } from '../../../services/contractSafety'

type UnknownRecord = Record<string, unknown>

export interface WritingCoordinate {
  volume: number
  chapter: number
  scene?: number
}

export interface ChapterNavigationItem extends WritingCoordinate {
  key: string
  label: string
  displayStatus: string
  workingStatus: string
  scenes: number[]
  outlineStatus: string
  outlineSnapshotToken: string | null
  startAction: PresentedAction | null
}

export interface PresentedTaskHistoryItem {
  taskId: string
  label: string
  isActive: boolean
  updatedAt: string
}

export interface PresentedAction {
  command: string
  label: string
  description: string
  statusLabel: string
  enabledByServer: boolean
  compatible: boolean
  danger: 'none' | 'confirm' | 'dangerous' | 'unknown'
  reasonCode: string | null
}

export interface PresentedReviewIssue {
  key: string
  title: string
  description: string
  severity: string
}

export interface PresentedDiffItem {
  key: string
  actionId: string
  title: string
  description: string
}

export interface ReadOnlyWritingWorkspaceModel {
  coordinate: WritingCoordinate
  displayStatus: string
  workingStatus: string
  canonicalStatus: string
  canonicalOnly: boolean
  selectedTaskId: string | null
  activeTaskId: string | null
  outlineSnapshotToken: string | null
  startAction: PresentedAction | null
  taskHistory: PresentedTaskHistoryItem[]
  outlineAvailable: boolean
  prose: { available: boolean; content: string; producerLabel: string }
  review: {
    available: boolean
    kindLabel: string
    releaseAllowed: boolean
    resultLabel: string
    issueCount: number
    issues: PresentedReviewIssue[]
  }
  diff: { available: boolean; items: PresentedDiffItem[]; authorizationPresent: boolean }
  approval: { ready: boolean; alreadyApproved: boolean; label: string; description: string }
  lifecycle: {
    phase: string
    label: string
    description: string
    busy: boolean
    failed: boolean
    known: boolean
    reasonCode: string | null
    recovery: { kind: string; reasonCode: string; message: string; instruction: string; target: string; canRetry: boolean } | null
  }
  writeback: {
    stateDeltaAvailable: boolean
    previewAvailable: boolean
    verificationStatus: string
    verificationMessage: string
    committed: boolean
  }
  actions: PresentedAction[]
  productionEffectMessage: string
  developerAvailable: boolean
}

export interface WritingWorkspaceResources {
  workspace: ChapterWorkspaceView
  snapshot: TaskSnapshotView | null
  content: ContentView | null
  canonicalContent: ContentView | null
  review: ReviewView | null
  revision: RevisionView | null
  approval: ApprovalView | null
  writeback: WritebackView | null
}

const record = (value: unknown): UnknownRecord => value && typeof value === 'object' && !Array.isArray(value)
  ? value as UnknownRecord
  : {}
const text = (value: unknown, fallback = '') => typeof value === 'string' && value.trim() ? value : fallback
const integer = (value: unknown): number | null => typeof value === 'number' && Number.isInteger(value) ? value : null
const boolean = (value: unknown) => value === true
const records = (value: unknown): UnknownRecord[] => Array.isArray(value) ? value.map(record) : []

function presentActions(value: unknown): PresentedAction[] {
  return records(value).map(presentCapability)
}

export function presentChapterDirectory(view: ChapterDirectoryView): ChapterNavigationItem[] {
  return view.chapters.flatMap((raw) => {
    const volume = integer(raw.volume)
    const chapter = integer(raw.chapter)
    if (volume === null || chapter === null) return []
    const scenes = Array.isArray(raw.scenes)
      ? raw.scenes.filter((scene): scene is number => typeof scene === 'number' && Number.isInteger(scene))
      : []
    const outline = record(raw.outline)
    const actions = presentActions(raw.available_actions)
    return [{
      volume,
      chapter,
      key: `${volume}:${chapter}`,
      label: `第 ${chapter} 章`,
      displayStatus: text(raw.display_status, '状态需要新版客户端支持'),
      workingStatus: text(raw.working_status, 'unknown'),
      scenes: [...new Set(scenes)].sort((left, right) => left - right),
      outlineStatus: text(outline.status, 'unknown'),
      outlineSnapshotToken: text(outline.outline_snapshot_token) || null,
      startAction: actions.find((action) => action.command === 'start_chapter') || null,
    }]
  })
}

function presentCapability(raw: UnknownRecord): PresentedAction {
  const capability = {
    schema_version: text(raw.schema_version, 'novel-gui-v1.0'),
    unknown_field_policy: text(raw.unknown_field_policy, 'ignore'),
    command: text(raw.command, 'unknown'),
    enabled: boolean(raw.enabled),
    label: text(raw.label, '需要新版客户端支持'),
    description: text(raw.description, '未知操作已安全禁用。'),
    danger: text(raw.danger, 'unknown'),
    required_fields: Array.isArray(raw.required_fields) ? raw.required_fields.filter((item): item is string => typeof item === 'string') : [],
    reason_code: typeof raw.reason_code === 'string' ? raw.reason_code : null,
  } as unknown as ActionCapability
  const safe = safeRuntimeAction(capability)
  const compatible = safe.compatibilityWarning === null
  return {
    command: capability.command,
    label: compatible ? capability.label : '需要新版客户端支持',
    description: compatible ? capability.description : '该操作来自更高版本合同，已安全禁用。',
    statusLabel: !compatible ? '不兼容' : safe.enabled ? 'Runtime 可用' : '当前不可用',
    enabledByServer: capability.enabled,
    compatible,
    danger: compatible ? capability.danger : 'unknown',
    reasonCode: capability.reason_code,
  }
}

const producerLabels: Readonly<Record<string, string>> = {
  generator: '生成稿', renderer: '生成稿', reviser: '修订稿', author: '作者修改稿',
}

function presentProducer(value: unknown) {
  const key = text(value).toLowerCase()
  return producerLabels[key] || (key ? '来源需要新版客户端支持' : '尚无候选稿')
}

function presentTaskHistory(workspace: ChapterWorkspaceView): PresentedTaskHistoryItem[] {
  return workspace.task_history.flatMap((raw, index) => {
    const taskId = text(raw.task_id)
    if (!taskId) return []
    return [{
      taskId,
      label: boolean(raw.is_active) ? '当前任务' : `历史任务 ${index + 1}`,
      isActive: boolean(raw.is_active),
      updatedAt: text(raw.updated_at),
    }]
  })
}

function presentReview(view: ReviewView | null, workspace: ChapterWorkspaceView) {
  const audit = record(view?.audit)
  const issues = records(audit.issues).map((issue, index) => ({
    key: text(issue.issue_id, `issue-${index}`),
    title: text(issue.title, text(issue.category, `审阅意见 ${index + 1}`)),
    description: text(issue.description, text(issue.message, '请查看审阅证据。')),
    severity: text(issue.severity, '未分级'),
  }))
  const available = boolean(workspace.review.available) && view !== null
  const reAudit = text(audit.kind) === 're_audit'
  const releaseAllowed = boolean(audit.release_allowed)
  return {
    available,
    kindLabel: reAudit ? 'Re-Audit' : 'Full Audit',
    releaseAllowed,
    resultLabel: available
      ? releaseAllowed ? '审阅通过，可以进入批准边界' : '审阅发现问题，需要继续处理'
      : '暂无审阅结果',
    issueCount: integer(audit.issue_count) ?? issues.length,
    issues,
  }
}

function presentDiff(view: RevisionView | null, workspace: ChapterWorkspaceView) {
  const items = (view?.actions || []).map((action, index) => {
    const actionId = text(action.action_id, `diff-${index}`)
    return {
      key: actionId,
      actionId,
      title: text(action.title, text(action.category, `修订项 ${index + 1}`)),
      description: text(action.description, text(action.instruction, text(action.reason, '等待作者查看。'))),
    }
  })
  return {
    available: boolean(workspace.revision.available) && view !== null,
    items,
    authorizationPresent: view?.authorization !== null,
  }
}

export function presentWritingWorkspace(resources: WritingWorkspaceResources): ReadOnlyWritingWorkspaceModel {
  const { workspace, snapshot, content, canonicalContent, review, revision, approval, writeback } = resources
  const chapter = record(workspace.chapter)
  const volume = integer(chapter.volume) ?? 0
  const chapterNumber = integer(chapter.chapter) ?? 0
  const scene = integer(chapter.scene)
  const activeDraft = record(snapshot?.active_draft)
  const producer = activeDraft.producer ?? workspace.draft.producer
  const approvalReady = approval?.ready === true
  const effect = record(workspace.production_effect)
  const progress = record(snapshot?.runtime_progress)
  const recoveryRecord = record(progress.recovery)
  const recovery = text(recoveryRecord.kind) ? {
    kind: text(recoveryRecord.kind),
    reasonCode: text(recoveryRecord.reason_code),
    message: text(recoveryRecord.message),
    instruction: text(recoveryRecord.instruction),
    target: text(recoveryRecord.target),
    canRetry: boolean(recoveryRecord.can_retry),
  } : null
  const writebackEffect = record(writeback?.production_effect)
  return {
    coordinate: { volume, chapter: chapterNumber, ...(scene === null ? {} : { scene }) },
    displayStatus: workspace.display_status,
    workingStatus: workspace.working_status,
    canonicalStatus: workspace.canonical_status,
    canonicalOnly: workspace.canonical_status === 'committed' && workspace.selected_task_id === null,
    selectedTaskId: workspace.selected_task_id,
    activeTaskId: workspace.active_task_id,
    outlineSnapshotToken: text(record(workspace.outline).outline_snapshot_token) || null,
    startAction: presentActions(workspace.available_actions).find((action) => action.command === 'start_chapter') || null,
    taskHistory: presentTaskHistory(workspace),
    outlineAvailable: text(workspace.outline.status) === 'available',
    prose: {
      available: content !== null || canonicalContent !== null,
      content: content?.content || canonicalContent?.content || '',
      producerLabel: content !== null ? presentProducer(producer) : canonicalContent !== null ? '已入库正稿' : presentProducer(producer),
    },
    review: presentReview(review, workspace),
    diff: presentDiff(revision, workspace),
    approval: {
      ready: approvalReady,
      alreadyApproved: Boolean(approval?.approval_id),
      label: approvalReady ? '正文已通过审阅，等待批准' : approval?.approval_id ? '当前稿件已精确批准' : '当前稿件尚未进入批准边界',
      description: approvalReady
        ? '批准请求由 Runtime 生成；界面只提交当前 snapshot 与 draft SHA。'
        : approval?.approval_id ? '同一份未变化稿件不需要重复批准。' : '只有具备有效 Audit / Re-Audit 证据的当前稿件才能成为批准目标。',
    },
    lifecycle: {
      phase: text(progress.phase, 'unknown'),
      label: text(progress.label, '状态需要新版客户端支持'),
      description: text(progress.description, '已安全禁用未知状态下的操作。'),
      busy: boolean(progress.busy),
      failed: boolean(progress.failed),
      known: boolean(progress.known),
      reasonCode: text(progress.reason_code) || null,
      recovery,
    },
    writeback: {
      stateDeltaAvailable: writeback?.state_delta !== null,
      previewAvailable: writeback?.preview !== null,
      verificationStatus: text(writebackEffect.status, 'unknown'),
      verificationMessage: text(writebackEffect.message, '尚无正式写回验证结果。'),
      committed: text(writebackEffect.status) === 'commit_verified',
    },
    actions: presentActions(workspace.available_actions),
    productionEffectMessage: text(effect.message, '当前无法确认正式资料状态。'),
    developerAvailable: workspace.developer_available,
  }
}
