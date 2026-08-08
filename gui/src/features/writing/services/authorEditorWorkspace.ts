import { computed, onBeforeUnmount, onMounted, reactive } from 'vue'
import type { CommandReceiptView, EditorWorkspaceView, SubmitAuthorEditRequest } from '../../../services/generated/contracts'
import type { WritingClient } from '../../../services/writing-client'
import { GuiApiError } from '../../../services/transport/errors'

export interface AuthorEditorBinding {
  storyId: string
  timelineId: string
  taskId: string
  snapshotToken: string
  artifactId: string
  sha256: string
  authoritativeContent: string
  submitAvailable: boolean
}

type SaveStatus = 'idle' | 'dirty' | 'saving' | 'saved' | 'conflict' | 'stale' | 'error' | 'submitted'
type EditorMode = 'reading' | 'editing' | 'comparing'

const errorMessage = (caught: unknown, fallback: string) => caught instanceof GuiApiError
  ? caught.message
  : caught instanceof Error ? caught.message : fallback
const newCommandId = () => globalThis.crypto?.randomUUID?.() || `author-edit-${Date.now()}-${Math.random().toString(16).slice(2)}`

export function useAuthorEditorWorkspace(client: WritingClient, afterSubmit: (receipt: CommandReceiptView) => Promise<void>) {
  const state = reactive({
    binding: null as AuthorEditorBinding | null,
    workspace: null as EditorWorkspaceView | null,
    remoteWorkspace: null as EditorWorkspaceView | null,
    buffer: '',
    mode: 'reading' as EditorMode,
    status: 'idle' as SaveStatus,
    error: '',
    composing: false,
    submitting: false,
    pendingCommandId: '',
  })
  let saveTimer: ReturnType<typeof setTimeout> | null = null
  let bindSequence = 0

  const canStart = computed(() => Boolean(state.binding?.artifactId))
  const canSubmit = computed(() => Boolean(
    state.binding?.submitAvailable && state.mode !== 'reading' && state.workspace
    && !state.workspace.submitted && !state.workspace.stale_base
    && !['dirty', 'saving', 'conflict', 'stale'].includes(state.status) && !state.submitting,
  ))

  function clearTimer() {
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = null
  }

  async function bind(binding: AuthorEditorBinding | null) {
    const sequence = ++bindSequence
    clearTimer()
    state.binding = binding
    state.remoteWorkspace = null
    state.error = ''
    if (!binding) {
      Object.assign(state, { workspace: null, buffer: '', mode: 'reading', status: 'idle' })
      return
    }
    const workspace = (await client.getEditorWorkspace(binding.storyId, binding.timelineId, binding.taskId)).workspace
    if (sequence !== bindSequence) return
    state.workspace = workspace
    if (workspace?.submitted && workspace.base_artifact_id !== binding.artifactId) {
      Object.assign(state, { buffer: binding.authoritativeContent, mode: 'reading', status: 'submitted' })
    } else if (workspace) {
      state.buffer = workspace.editor_content
      state.mode = 'editing'
      state.status = workspace.submitted ? 'submitted' : workspace.stale_base ? 'stale' : 'saved'
    } else {
      Object.assign(state, { buffer: binding.authoritativeContent, mode: 'reading', status: 'idle' })
    }
  }

  async function saveNow() {
    clearTimer()
    const binding = state.binding
    if (!binding || state.mode === 'reading' || state.submitting || state.workspace?.submitted) return false
    state.status = 'saving'
    state.error = ''
    try {
      const envelope = await client.autosaveEditorWorkspace(binding.storyId, binding.timelineId, binding.taskId, {
        expected_workspace_revision: state.workspace?.workspace_revision || 0,
        base_artifact_id: state.workspace && !state.workspace.submitted ? state.workspace.base_artifact_id : binding.artifactId,
        base_sha256: state.workspace && !state.workspace.submitted ? state.workspace.base_sha256 : binding.sha256,
        editor_content: state.buffer,
      })
      state.workspace = envelope.workspace
      state.remoteWorkspace = null
      state.status = envelope.workspace?.stale_base ? 'stale' : 'saved'
      return state.status === 'saved'
    } catch (caught) {
      const code = caught instanceof GuiApiError ? caught.presented?.code : null
      state.status = code === 'WORKSPACE_REVISION_CONFLICT' ? 'conflict' : code === 'WORKSPACE_BASE_STALE' ? 'stale' : 'error'
      state.error = errorMessage(caught, '自动保存失败，正文仍保留在当前窗口。')
      if (state.status === 'conflict') {
        try {
          state.remoteWorkspace = (await client.getEditorWorkspace(binding.storyId, binding.timelineId, binding.taskId)).workspace
        } catch { /* The local buffer remains intact. */ }
      }
      return false
    }
  }

  async function startEditing() {
    if (!state.binding || !canStart.value) return
    state.buffer = state.binding.authoritativeContent
    state.mode = 'editing'
    state.status = 'dirty'
    await saveNow()
  }

  function input(value: string) {
    if (state.mode === 'reading') return
    state.buffer = value
    state.status = state.workspace?.stale_base ? 'stale' : 'dirty'
    state.error = ''
    if (state.composing) return
    clearTimer()
    saveTimer = setTimeout(saveNow, 800)
  }

  function compositionStart() {
    state.composing = true
    clearTimer()
  }

  function compositionEnd(value: string) {
    state.composing = false
    input(value)
  }

  async function restoreRemote() {
    const binding = state.binding
    if (!binding) return
    const workspace = state.remoteWorkspace || (await client.getEditorWorkspace(binding.storyId, binding.timelineId, binding.taskId)).workspace
    if (!workspace) return
    Object.assign(state, {
      workspace, remoteWorkspace: null, buffer: workspace.editor_content,
      mode: 'editing', status: workspace.stale_base ? 'stale' : 'saved', error: '',
    })
  }

  function compare() {
    if (state.mode !== 'reading') state.mode = state.mode === 'comparing' ? 'editing' : 'comparing'
  }

  async function discard() {
    const binding = state.binding
    const workspace = state.workspace
    if (!binding || !workspace) return
    try {
      const envelope = await client.discardEditorWorkspace(binding.storyId, binding.timelineId, binding.taskId, {
        expected_workspace_revision: workspace.workspace_revision,
      })
      Object.assign(state, {
        workspace: envelope.workspace, remoteWorkspace: null, buffer: binding.authoritativeContent,
        mode: 'reading', status: 'idle', error: '', pendingCommandId: '',
      })
    } catch (caught) {
      state.status = caught instanceof GuiApiError && caught.presented?.code === 'WORKSPACE_REVISION_CONFLICT' ? 'conflict' : 'error'
      state.error = errorMessage(caught, '无法丢弃自动保存草稿。')
    }
  }

  async function copyBuffer() {
    await navigator.clipboard?.writeText(state.buffer)
  }

  async function submit() {
    const binding = state.binding
    if (!binding || state.submitting) return
    if (state.status === 'dirty' && !(await saveNow())) return
    if (!canSubmit.value) return
    state.submitting = true
    state.error = ''
    const request: SubmitAuthorEditRequest = {
      command_id: state.pendingCommandId || newCommandId(), story_id: binding.storyId, timeline_id: binding.timelineId, task_id: binding.taskId,
      expected_snapshot_token: binding.snapshotToken,
      base_artifact_id: state.workspace!.base_artifact_id,
      base_draft_sha256: state.workspace!.base_sha256,
      edited_content: state.buffer,
    }
    try {
      state.pendingCommandId = request.command_id
      const receipt = await client.submitAuthorEdit(request)
      state.workspace = state.workspace ? { ...state.workspace, submitted: true, submission_receipt: receipt.command_receipt } : null
      state.status = 'submitted'
      state.mode = 'reading'
      state.pendingCommandId = ''
      await afterSubmit(receipt)
    } catch (caught) {
      state.status = 'error'
      state.error = errorMessage(caught, '提交未完成；自动保存正文仍然保留。')
    } finally {
      state.submitting = false
    }
  }

  const beforeUnload = (event: BeforeUnloadEvent) => {
    if (state.status !== 'dirty') return
    event.preventDefault()
    event.returnValue = ''
  }
  onMounted(() => window.addEventListener('beforeunload', beforeUnload))
  onBeforeUnmount(() => {
    clearTimer()
    window.removeEventListener('beforeunload', beforeUnload)
  })

  return { state, canStart, canSubmit, bind, saveNow, startEditing, input, compositionStart, compositionEnd, restoreRemote, compare, discard, copyBuffer, submit }
}

export type AuthorEditorController = ReturnType<typeof useAuthorEditorWorkspace>
