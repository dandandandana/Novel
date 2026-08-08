import { computed, reactive } from 'vue'
import type {
  ApproveDraftRequest,
  AuthorizeRevisionRequest,
  CommandReceiptView,
  RetryTaskRequest,
} from '../../../services/generated/contracts'
import type { WritingClient } from '../../../services/writing-client'
import { GuiApiError } from '../../../services/transport/errors'
import type { ReadOnlyWritingWorkspaceModel, WritingWorkspaceResources } from '../model/writingWorkspacePresenter'

type ConfirmKind = 'revision' | 'approval' | null
type OperationStatus = 'idle' | 'authorizing' | 'approving' | 'retrying' | 'refreshing' | 'success' | 'stale' | 'error'
type UnknownRecord = Record<string, unknown>

interface LifecycleBinding {
  storyId: string
  timelineId: string
  taskId: string
  snapshotToken: string
  stateKnown: boolean
  progress: UnknownRecord
  draftSha256: string | null
  revisionPlanSha256: string | null
  revisionActionIds: string[]
  approvalDraftSha256: string | null
  approvalId: string | null
  retryStage: string | null
  authorizeAvailable: boolean
  approvalAvailable: boolean
  retryAvailable: boolean
}

const record = (value: unknown): UnknownRecord => value && typeof value === 'object' && !Array.isArray(value)
  ? value as UnknownRecord
  : {}
const text = (value: unknown) => typeof value === 'string' && value ? value : null
const newCommandId = (prefix: string) => globalThis.crypto?.randomUUID?.() || `${prefix}-${Date.now()}-${Math.random().toString(16).slice(2)}`

export function useWritingLifecycleCommands(client: WritingClient, refreshAuthoritative: () => Promise<void>) {
  const state = reactive({
    binding: null as LifecycleBinding | null,
    selectedActionIds: [] as string[],
    confirm: null as ConfirmKind,
    status: 'idle' as OperationStatus,
    progress: {} as UnknownRecord,
    error: '',
    lastReceipt: null as CommandReceiptView | null,
    pendingCommandIds: {} as Record<string, string>,
  })
  let pollGeneration = 0

  const busy = computed(() => ['authorizing', 'approving', 'retrying', 'refreshing'].includes(state.status))
  const canAuthorize = computed(() => Boolean(
    state.binding?.stateKnown && state.binding.authorizeAvailable
    && state.binding.draftSha256 && state.binding.revisionPlanSha256
    && state.selectedActionIds.length && !busy.value,
  ))
  const canApprove = computed(() => Boolean(
    state.binding?.stateKnown && state.binding.approvalAvailable
    && state.binding.approvalDraftSha256 && !state.binding.approvalId && !busy.value,
  ))
  const canRetry = computed(() => Boolean(
    state.binding?.stateKnown && state.binding.retryAvailable && state.binding.retryStage && !busy.value,
  ))
  const progressLabel = computed(() => text(state.progress.label) || '正在读取 Runtime 状态')
  const progressDescription = computed(() => text(state.progress.description) || '命令完成后会重新读取权威 snapshot。')

  function bind(
    storyId: string,
    timelineId: string,
    resources: WritingWorkspaceResources,
    model: ReadOnlyWritingWorkspaceModel,
  ) {
    const snapshot = resources.snapshot
    const taskId = resources.workspace.selected_task_id
    if (!snapshot || !taskId) {
      state.binding = null
      state.selectedActionIds = []
      state.progress = {}
      return
    }
    const checkpoint = record(snapshot.checkpoint)
    const action = (command: string) => model.actions.find((item) => item.command === command)
    const revisionIds = model.diff.items.map((item) => item.actionId)
    const samePlan = state.binding?.revisionPlanSha256 === resources.revision?.revision_plan_sha256
    state.binding = {
      storyId,
      timelineId,
      taskId,
      snapshotToken: snapshot.snapshot_token,
      stateKnown: model.lifecycle.known,
      progress: record(snapshot.runtime_progress),
      draftSha256: resources.revision?.draft_sha256 || null,
      revisionPlanSha256: resources.revision?.revision_plan_sha256 || null,
      revisionActionIds: revisionIds,
      approvalDraftSha256: resources.approval?.draft_sha256 || null,
      approvalId: resources.approval?.approval_id || null,
      retryStage: text(checkpoint.stage_id) || text(checkpoint.stage) || text(checkpoint.current_stage),
      authorizeAvailable: Boolean(action('authorize_revision')?.enabledByServer && action('authorize_revision')?.compatible),
      approvalAvailable: Boolean(action('approve_draft')?.enabledByServer && action('approve_draft')?.compatible && resources.approval?.ready),
      retryAvailable: Boolean(action('retry_task')?.enabledByServer && action('retry_task')?.compatible),
    }
    state.progress = record(snapshot.runtime_progress)
    state.selectedActionIds = samePlan
      ? state.selectedActionIds.filter((id) => revisionIds.includes(id))
      : []
  }

  function toggleAction(actionId: string) {
    if (!state.binding?.revisionActionIds.includes(actionId) || busy.value) return
    state.selectedActionIds = state.selectedActionIds.includes(actionId)
      ? state.selectedActionIds.filter((id) => id !== actionId)
      : [...state.selectedActionIds, actionId]
  }

  function selectAllActions() {
    if (!state.binding || busy.value) return
    state.selectedActionIds = [...state.binding.revisionActionIds]
  }

  function requestRevisionAuthorization() {
    if (canAuthorize.value) state.confirm = 'revision'
  }

  function requestApproval() {
    if (canApprove.value) state.confirm = 'approval'
  }

  function closeConfirm() {
    if (!busy.value) state.confirm = null
  }

  async function pollUntilSettled(isSettled: () => boolean, generation: number) {
    while (!isSettled() && generation === pollGeneration) {
      await new Promise((resolve) => setTimeout(resolve, 350))
      const binding = state.binding
      if (!binding || isSettled() || generation !== pollGeneration) break
      try {
        const snapshot = await client.getSnapshot(binding.storyId, binding.timelineId, binding.taskId)
        state.progress = record(snapshot.runtime_progress)
      } catch {
        // The authoritative refresh after command completion remains the recovery path.
      }
    }
  }

  async function executeWithPolling(dispatch: () => Promise<CommandReceiptView>) {
    let settled = false
    const generation = ++pollGeneration
    const polling = pollUntilSettled(() => settled, generation)
    try {
      return await dispatch()
    } finally {
      settled = true
      await polling
    }
  }

  async function finishCommand(receipt: CommandReceiptView, commandKind: string) {
    state.lastReceipt = receipt
    delete state.pendingCommandIds[commandKind]
    await refreshAuthoritative()
    state.status = 'success'
    state.error = ''
  }

  async function handleFailure(caught: unknown) {
    const code = caught instanceof GuiApiError ? caught.presented?.code || '' : ''
    const stale = code.includes('STALE') || code.includes('SNAPSHOT')
    state.status = stale ? 'stale' : 'error'
    state.error = caught instanceof Error ? caught.message : '命令未完成；请重新检查 Runtime 状态。'
    if (stale) {
      state.pendingCommandIds = {}
      await refreshAuthoritative()
    }
  }

  async function authorizeRevision() {
    const binding = state.binding
    if (!binding || !canAuthorize.value || !binding.draftSha256 || !binding.revisionPlanSha256) return
    state.confirm = null
    state.status = 'authorizing'
    state.error = ''
    const request: AuthorizeRevisionRequest = {
      command_id: state.pendingCommandIds.revision || newCommandId('revision'),
      story_id: binding.storyId,
      timeline_id: binding.timelineId,
      task_id: binding.taskId,
      snapshot_token: binding.snapshotToken,
      draft_sha256: binding.draftSha256,
      revision_plan_sha256: binding.revisionPlanSha256,
      authorized_action_ids: [...state.selectedActionIds],
    }
    state.pendingCommandIds.revision = request.command_id
    try {
      await finishCommand(await executeWithPolling(() => client.authorizeRevision(request)), 'revision')
    } catch (caught) {
      await handleFailure(caught)
    }
  }

  async function approveDraft() {
    const binding = state.binding
    if (!binding || !canApprove.value || !binding.approvalDraftSha256) return
    state.confirm = null
    state.status = 'approving'
    state.error = ''
    const request: ApproveDraftRequest = {
      command_id: state.pendingCommandIds.approval || newCommandId('approval'),
      story_id: binding.storyId,
      timeline_id: binding.timelineId,
      task_id: binding.taskId,
      snapshot_token: binding.snapshotToken,
      draft_sha256: binding.approvalDraftSha256,
    }
    state.pendingCommandIds.approval = request.command_id
    try {
      await finishCommand(await executeWithPolling(() => client.approveDraft(request)), 'approval')
    } catch (caught) {
      await handleFailure(caught)
    }
  }

  async function retryTechnicalFailure() {
    const binding = state.binding
    if (!binding || !canRetry.value || !binding.retryStage) return
    state.status = 'retrying'
    state.error = ''
    const request: RetryTaskRequest = {
      command_id: state.pendingCommandIds.retry || newCommandId('retry'),
      story_id: binding.storyId,
      timeline_id: binding.timelineId,
      task_id: binding.taskId,
      stage: binding.retryStage,
    }
    state.pendingCommandIds.retry = request.command_id
    try {
      await finishCommand(await executeWithPolling(() => client.retryTask(request)), 'retry')
    } catch (caught) {
      await handleFailure(caught)
    }
  }

  async function reconcile() {
    state.status = 'refreshing'
    state.error = ''
    try {
      await refreshAuthoritative()
      state.status = 'idle'
    } catch (caught) {
      state.status = 'error'
      state.error = caught instanceof Error ? caught.message : '无法重新读取 Runtime 状态。'
    }
  }

  async function confirmRequestedAction() {
    if (state.confirm === 'revision') await authorizeRevision()
    else if (state.confirm === 'approval') await approveDraft()
  }

  return {
    state,
    busy,
    canAuthorize,
    canApprove,
    canRetry,
    progressLabel,
    progressDescription,
    bind,
    toggleAction,
    selectAllActions,
    requestRevisionAuthorization,
    requestApproval,
    closeConfirm,
    confirmRequestedAction,
    retryTechnicalFailure,
    reconcile,
  }
}

export type WritingLifecycleController = ReturnType<typeof useWritingLifecycleCommands>
